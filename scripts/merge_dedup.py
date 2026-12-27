# -*- coding: utf-8 -*-
"""
merge_dedup.py — mescla dois bancos ChatStorage.sqlite do WhatsApp (iOS)
num só, sem duplicar conversas e sem quebrar a ordenação/paginação interna.

Contexto: dois iPhones, dois backups do MESMO WhatsApp "normal" (não
Business), um com histórico antigo (`OLD_DB`) e outro com histórico recente
(`NEW_DB`), sobrepondo-se num CORTE de data. O objetivo é um banco único que
o app aceite como uma continuação normal da conversa, não como "duas
conversas coladas".

Uso: ajuste a seção CONFIG abaixo e rode com Python 3.10+ (só biblioteca
padrão — sqlite3, pathlib, etc.). Veja `../metodo/algoritmo-de-mesclagem.md`
para a explicação completa do algoritmo e `../metodo/bugs-encontrados.md`
para o porquê de cada FIX abaixo existir.

FIX 1 — identidade desatualizada: ao mesclar uma sessão "recente" numa
"antiga" já existente, atualiza também `ZPARTNERNAME` (nome exibido) e
mescla os campos úteis de `ZWAGROUPINFO` (assunto do grupo, timestamp,
dono da última mensagem, foto) quando o lado recente é de fato mais novo.
Sem isso, grupos renomeados ficam com o nome antigo mesmo depois de
mesclados.

FIX 3 — a causa raiz principal: `ZWAMESSAGE.ZSORT` é um contador LOCAL POR
CONVERSA (cada chat reinicia do 1), usado pelo WhatsApp para ordenar/paginar
a conversa — independente de `ZMESSAGEDATE` e de `Z_PK`. Copiar esse valor
sem renumerar faz as mensagens novas entrarem com um número MENOR que as
milhares de mensagens antigas já existentes: elas ficam "enterradas" no
início da conversa, inacessíveis por scroll normal, mesmo aparecendo
corretamente na busca. A correção renumera as mensagens migradas para
continuar a sequência própria da conversa de destino, preservando a ordem
relativa entre elas.

FIX 4 — a causa raiz mais sutil: `ZWACHATSESSION.ZMESSAGECOUNTER` NÃO é uma
contagem de mensagens — é exatamente `MAX(ZSORT) + 1` daquela conversa, ou
seja, o cursor que o WhatsApp usa para saber que `ZSORT` dar à PRÓXIMA
mensagem nova (enviada ou recebida) naquela conversa. Um `MAX(contador
antigo, contador recente)` ingênuo mantém o valor antigo (que é sempre
maior), então mesmo depois do FIX 3 renumerar tudo, o cursor fica preso no
limite antigo/recente — e toda mensagem nova enviada/recebida DEPOIS da
restauração colide com uma mensagem já existente naquele ZSORT. Só aparece
usando o WhatsApp de verdade depois de restaurar, não em nenhuma inspeção
estática do banco. A correção recalcula esse campo para TODAS as conversas
como `MAX(ZSORT) + 1`.

Uma hipótese testada e descartada: normalizar `ZFROMJID`/`ZTOJID` das
mensagens migradas (que ficam com o JID `@lid` recente em vez do JID antigo
da conversa) não é necessário — esse padrão já existe naturalmente em
conversas antigas que sempre funcionaram (parte da migração gradual do
WhatsApp para identidades `@lid`), não é um bug introduzido pela mesclagem.
"""
import sqlite3
import pathlib
import shutil
import sys
import collections
import re

# --------------------------------------------------------------------------
# CONFIG — ajuste para o seu caso
# --------------------------------------------------------------------------
OLD_DB = pathlib.Path(r'C:\caminho\para\backup_antigo\ChatStorage.sqlite')
NEW_DB = pathlib.Path(r'C:\caminho\para\backup_recente\ChatStorage.sqlite')
OUT_DB = pathlib.Path(r'C:\caminho\para\saida\ChatStorage.sqlite')
# --------------------------------------------------------------------------

sys.stdout.reconfigure(encoding='utf-8')
if OUT_DB.resolve() in (OLD_DB.resolve(), NEW_DB.resolve()):
    sys.exit('OUT_DB não pode ser um dos bancos de entrada: ele seria apagado.')
OUT_DB.parent.mkdir(parents=True, exist_ok=True)
if OUT_DB.exists():
    OUT_DB.unlink()
shutil.copy2(OLD_DB, OUT_DB)

con = sqlite3.connect(OUT_DB)
con.row_factory = sqlite3.Row
con.execute('pragma foreign_keys=off')
con.execute('pragma journal_mode=off')
con.execute('pragma synchronous=off')
con.execute('attach database ? as src', (str(NEW_DB),))

# O corte é o timestamp da última mensagem do banco ANTIGO: tudo depois
# disso, no banco recente, é considerado "novo" e precisa ser importado.
cutoff = con.execute('select max(ZMESSAGEDATE) from ZWAMESSAGE').fetchone()[0]
print('cutoff', cutoff, con.execute("select datetime(?+978307200,'unixepoch')", (cutoff,)).fetchone()[0])
sel_msg = [r[0] for r in con.execute('select Z_PK from src.ZWAMESSAGE where ZMESSAGEDATE > ?', (cutoff,))]
sel_msg_set = set(sel_msg)
print('selected messages', len(sel_msg))


def collect(sql, params=()):
    return {r[0] for r in con.execute(sql, params) if r[0] is not None and r[0] != 0}


def placeholders(vals):
    return ','.join('?' * len(vals))


def collect_in(sql, ids):
    """collect() em lotes: o SQLite limita o número de variáveis por consulta."""
    ids = list(ids)
    found = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        found |= collect(sql % placeholders(chunk), chunk)
    return found


# Junta tudo que essas mensagens novas referenciam: mídia, infos de entrega,
# data items, e as conversas/membros de grupo que elas pertencem.
sel_media = collect_in('select ZMEDIAITEM from src.ZWAMESSAGE where Z_PK in (%s)', sel_msg)
sel_media |= collect_in('select Z_PK from src.ZWAMEDIAITEM where ZMESSAGE in (%s)', sel_msg)
sel_info = collect_in('select ZMESSAGEINFO from src.ZWAMESSAGE where Z_PK in (%s)', sel_msg)
sel_info |= collect_in('select Z_PK from src.ZWAMESSAGEINFO where ZMESSAGE in (%s)', sel_msg)
sel_data = collect_in('select Z_PK from src.ZWAMESSAGEDATAITEM where ZMESSAGE in (%s)', sel_msg)
sel_chat = collect_in('select ZCHATSESSION from src.ZWAMESSAGE where Z_PK in (%s)', sel_msg)
sel_chat |= collect_in('select ZLASTSESSION from src.ZWAMESSAGE where Z_PK in (%s)', sel_msg)
sel_groupmember = collect_in('select ZGROUPMEMBER from src.ZWAMESSAGE where Z_PK in (%s)', sel_msg)
if sel_groupmember:
    sel_chat |= collect_in('select ZCHATSESSION from src.ZWAGROUPMEMBER where Z_PK in (%s)', sel_groupmember)
    sel_chat |= collect_in('select ZRECENTGROUPCHAT from src.ZWAGROUPMEMBER where Z_PK in (%s)', sel_groupmember)


def norm(s):
    return re.sub(r'\s+', ' ', (s or '').strip()).casefold()


def looks_like_raw_number(s):
    """True se a string, tirando dígitos/+/espaços/traços/marcas RTL, fica vazia."""
    s = (s or '').strip()
    if not s:
        return False
    stripped = re.sub(r'[+\d\s\-\u200e\u200f\u202a\u202b\u202c\u2011\u2012\u2013\u2010]', '', s)
    return stripped == ''


# --------------------------------------------------------------------------
# Detecção de duplicatas: uma conversa "recente" é a MESMA conversa "antiga"
# quando o JID bate exatamente, OU quando o JID recente é um `@lid` (a
# identidade nova do WhatsApp) e o nome exibido bate, de forma única, com
# uma conversa antiga que não seja `@status`.
# --------------------------------------------------------------------------
old_sessions = [dict(r) for r in con.execute("select Z_PK,ZCONTACTJID,ZPARTNERNAME,ZLASTMESSAGEDATE from ZWACHATSESSION where coalesce(ZCONTACTJID,'')!=''")]
old_by_jid = {r['ZCONTACTJID']: r for r in old_sessions if not (r['ZCONTACTJID'] or '').endswith('@status')}
name_map = collections.defaultdict(list)
for r in old_sessions:
    jid = r['ZCONTACTJID'] or ''
    nm = norm(r['ZPARTNERNAME'])
    if nm and not jid.endswith('@status'):
        name_map[nm].append(r)

chat_existing_map = {}  # Z_PK (recente) -> Z_PK (antigo, sobrevive)
exact_count = name_count = 0
if sel_chat:
    # A mais recente por último: se duas viram uma, valem o nome e a última mensagem dela.
    src_chats = [dict(r) for r in con.execute('select Z_PK,ZCONTACTJID,ZPARTNERNAME,ZLASTMESSAGEDATE from src.ZWACHATSESSION where Z_PK in (%s) order by ZLASTMESSAGEDATE' % placeholders(list(sel_chat)), list(sel_chat))]
    for r in src_chats:
        jid = r['ZCONTACTJID'] or ''
        nm = norm(r['ZPARTNERNAME'])
        if jid in old_by_jid:
            chat_existing_map[r['Z_PK']] = old_by_jid[jid]['Z_PK']
            exact_count += 1
        elif jid.endswith('@lid') and nm and len(name_map[nm]) == 1:
            chat_existing_map[r['Z_PK']] = name_map[nm][0]['Z_PK']
            name_count += 1
            print('REVISAR unida só pelo nome:', r['ZPARTNERNAME'], jid, '->', name_map[nm][0]['ZCONTACTJID'])
        elif jid.endswith('@lid'):
            print('REVISAR @lid sem par, vai entrar como conversa separada:', r['ZPARTNERNAME'], jid)
print('chat existing map exact', exact_count, 'name', name_count)
sel_chat_insert = sel_chat - set(chat_existing_map.keys())

# Mesma lógica para membros de grupo: reaproveita o membro antigo se o JID
# dele já existir na conversa de destino.
old_gm_by = {}
for r in con.execute("select Z_PK,ZCHATSESSION,ZMEMBERJID from ZWAGROUPMEMBER where ZCHATSESSION is not null and coalesce(ZMEMBERJID,'')!=''"):
    old_gm_by[(r['ZCHATSESSION'], r['ZMEMBERJID'])] = r['Z_PK']
gm_existing_map = {}
if sel_groupmember:
    gm_rows = [dict(r) for r in con.execute('select Z_PK,ZCHATSESSION,ZMEMBERJID from src.ZWAGROUPMEMBER where Z_PK in (%s)' % placeholders(list(sel_groupmember)), list(sel_groupmember))]
    for r in gm_rows:
        src_chat = r['ZCHATSESSION']
        if src_chat in chat_existing_map and r['ZMEMBERJID']:
            key = (chat_existing_map[src_chat], r['ZMEMBERJID'])
            if key in old_gm_by:
                gm_existing_map[r['Z_PK']] = old_gm_by[key]
print('groupmember existing mapped', len(gm_existing_map))
sel_groupmember_insert = sel_groupmember - set(gm_existing_map.keys())

sel_groupinfo = set()
sel_props = set()
if sel_chat_insert:
    sel_groupinfo |= collect_in('select ZGROUPINFO from src.ZWACHATSESSION where Z_PK in (%s)', sel_chat_insert)
    sel_props |= collect_in('select ZPROPERTIES from src.ZWACHATSESSION where Z_PK in (%s)', sel_chat_insert)
sel_vcard = collect_in('select Z_PK from src.ZWAVCARDMENTION where ZMEDIAITEM in (%s)', sel_media)
contact_jids = [r[0] for r in con.execute('select ZCONTACTJID from src.ZWACHATSESSION where Z_PK in (%s)' % placeholders(list(sel_chat)), list(sel_chat)) if r[0]] if sel_chat else []
sel_profilepic = collect_in('select Z_PK from src.ZWAPROFILEPICTUREITEM where ZJID in (%s)', contact_jids)

selections = {
    'ZWACHATPROPERTIES': sel_props,
    'ZWACHATSESSION': sel_chat_insert,
    'ZWAGROUPINFO': sel_groupinfo,
    'ZWAGROUPMEMBER': sel_groupmember_insert,
    'ZWAMEDIAITEM': sel_media,
    'ZWAMESSAGE': sel_msg_set,
    'ZWAMESSAGEDATAITEM': sel_data,
    'ZWAMESSAGEINFO': sel_info,
    'ZWAPROFILEPICTUREITEM': sel_profilepic,
    'ZWAVCARDMENTION': sel_vcard,
}
for t, s in selections.items():
    print(t, len(s))

tables = [r[0] for r in con.execute("select name from sqlite_master where type='table' and name like 'ZWA%' order by name")]
offset = {t: con.execute(f'select coalesce(max(Z_PK),0) from {t}').fetchone()[0] for t in tables}
offset_before = dict(offset)  # snapshot ANTES de qualquer insert

# Colunas de cada tabela que são chave estrangeira pra outra tabela, e para
# qual tabela apontam — usado para remapear Z_PK ao copiar linhas.
refs = {
    'ZWACHATPROPERTIES': {'ZCHATSESSION': 'ZWACHATSESSION'},
    'ZWACHATSESSION': {'ZGROUPINFO': 'ZWAGROUPINFO', 'ZLASTMESSAGE': 'ZWAMESSAGE', 'ZPROPERTIES': 'ZWACHATPROPERTIES'},
    'ZWAGROUPINFO': {'ZCHATSESSION': 'ZWACHATSESSION', 'ZLASTMESSAGEOWNER': 'ZWAGROUPMEMBER'},
    'ZWAGROUPMEMBER': {'ZCHATSESSION': 'ZWACHATSESSION', 'ZRECENTGROUPCHAT': 'ZWACHATSESSION'},
    'ZWAMEDIAITEM': {'ZMESSAGE': 'ZWAMESSAGE'},
    'ZWAMESSAGE': {'ZCHATSESSION': 'ZWACHATSESSION', 'ZGROUPMEMBER': 'ZWAGROUPMEMBER', 'ZLASTSESSION': 'ZWACHATSESSION', 'ZMEDIAITEM': 'ZWAMEDIAITEM', 'ZMESSAGEINFO': 'ZWAMESSAGEINFO', 'ZPARENTMESSAGE': 'ZWAMESSAGE'},
    'ZWAMESSAGEDATAITEM': {'ZMESSAGE': 'ZWAMESSAGE'},
    'ZWAMESSAGEINFO': {'ZMESSAGE': 'ZWAMESSAGE'},
    'ZWAVCARDMENTION': {'ZMEDIAITEM': 'ZWAMEDIAITEM'},
}


def mapval(tab, val):
    """Remapeia um Z_PK do banco recente para o Z_PK correspondente no banco
    de saída: aponta pra conversa/membro já existente se houver, senão
    desloca pelo offset (evita colisão de PK entre os dois bancos)."""
    if val is None or val == 0:
        return val
    val = int(val)
    if tab == 'ZWACHATSESSION' and val in chat_existing_map:
        return chat_existing_map[val]
    if tab == 'ZWAGROUPMEMBER' and val in gm_existing_map:
        return gm_existing_map[val]
    if tab in selections and val not in selections[tab]:
        return None
    return val + offset[tab]


def insert_rows(t, ids):
    if not ids:
        return 0
    cols = [r[1] for r in con.execute(f'pragma table_info({t})')]
    sql = f'insert into {t} ({",".join(cols)}) values ({",".join("?" * len(cols))})'
    inserted = 0
    ids_sorted = sorted(ids)
    for i in range(0, len(ids_sorted), 500):
        chunk = ids_sorted[i:i + 500]
        rows = con.execute(f'select {",".join(cols)} from src.{t} where Z_PK in ({placeholders(chunk)}) order by Z_PK', chunk).fetchall()
        for row in rows:
            row = list(row)
            for idx, c in enumerate(cols):
                if c == 'Z_PK':
                    row[idx] = int(row[idx]) + offset[t]
                elif c in refs.get(t, {}):
                    row[idx] = mapval(refs[t][c], row[idx])
            con.execute(sql, row)
            inserted += 1
    return inserted


# Ordem importa: tabelas referenciadas primeiro (grupos/membros antes de
# sessões, sessões antes de mensagens, etc.).
order = ['ZWACHATPROPERTIES', 'ZWAGROUPMEMBER', 'ZWAGROUPINFO', 'ZWACHATSESSION', 'ZWAMESSAGEINFO', 'ZWAMEDIAITEM', 'ZWAMESSAGE', 'ZWAMESSAGEDATAITEM', 'ZWAPROFILEPICTUREITEM', 'ZWAVCARDMENTION']
for t in order:
    print('inserted', t, insert_rows(t, selections.get(t, set())))


def update_ref(table, col, target):
    """Corrige referências circulares (ex: ZWACHATSESSION.ZLASTMESSAGE aponta
    pra uma mensagem que só existe depois de ZWAMESSAGE ser inserida)."""
    ids = selections.get(table, set())
    if not ids:
        return
    for sid in sorted(ids):
        val = con.execute(f'select {col} from src.{table} where Z_PK=?', (sid,)).fetchone()[0]
        mapped = mapval(target, val)
        con.execute(f'update {table} set {col}=? where Z_PK=?', (mapped, sid + offset[table]))


for table, col, target in [
    ('ZWAGROUPINFO', 'ZCHATSESSION', 'ZWACHATSESSION'),
    ('ZWAGROUPINFO', 'ZLASTMESSAGEOWNER', 'ZWAGROUPMEMBER'),
    ('ZWACHATSESSION', 'ZGROUPINFO', 'ZWAGROUPINFO'),
    ('ZWACHATSESSION', 'ZLASTMESSAGE', 'ZWAMESSAGE'),
    ('ZWACHATSESSION', 'ZPROPERTIES', 'ZWACHATPROPERTIES'),
    ('ZWAMEDIAITEM', 'ZMESSAGE', 'ZWAMESSAGE'),
    ('ZWAMESSAGEINFO', 'ZMESSAGE', 'ZWAMESSAGE'),
]:
    update_ref(table, col, target)

# Atualiza as conversas já existentes com os metadados da última mensagem
# importada, para a UI mostrar uma conversa só, atual.
for src_chat, dst_chat in chat_existing_map.items():
    latest = con.execute('select Z_PK,ZMESSAGEDATE,ZTEXT from src.ZWAMESSAGE where ZMESSAGEDATE > ? and (ZCHATSESSION=? or ZLASTSESSION=?) order by ZMESSAGEDATE desc limit 1', (cutoff, src_chat, src_chat)).fetchone()
    srcrow = con.execute('select ZLASTMESSAGEDATE,ZLASTMESSAGETEXT,ZMESSAGECOUNTER,ZUNREADCOUNT,ZSAVEDINPUT from src.ZWACHATSESSION where Z_PK=?', (src_chat,)).fetchone()
    if latest:
        mapped_msg = mapval('ZWAMESSAGE', latest['Z_PK'])
        con.execute('update ZWACHATSESSION set ZLASTMESSAGE=?, ZLASTMESSAGEDATE=?, ZLASTMESSAGETEXT=?, ZMESSAGECOUNTER=max(coalesce(ZMESSAGECOUNTER,0),?), ZSAVEDINPUT=coalesce(?,ZSAVEDINPUT) where Z_PK=?',
                    (mapped_msg, srcrow['ZLASTMESSAGEDATE'], srcrow['ZLASTMESSAGETEXT'], srcrow['ZMESSAGECOUNTER'] or 0, srcrow['ZSAVEDINPUT'], dst_chat))

# ---------------------------------------------------------------------------
# FIX 1 — nome exibido e ZWAGROUPINFO desatualizados após a mesclagem.
# ---------------------------------------------------------------------------
name_updates = 0
group_info_updates = 0
for src_chat, dst_chat in chat_existing_map.items():
    src_row = con.execute('select ZCONTACTJID,ZPARTNERNAME,ZGROUPINFO from src.ZWACHATSESSION where Z_PK=?', (src_chat,)).fetchone()
    dst_row = con.execute('select ZCONTACTJID,ZPARTNERNAME from ZWACHATSESSION where Z_PK=?', (dst_chat,)).fetchone()
    recent_name = src_row['ZPARTNERNAME']
    old_name = dst_row['ZPARTNERNAME']
    if recent_name and recent_name != old_name:
        # Prefere o nome mais recente, exceto quando ele é só um número de
        # telefone puro e o antigo já é um nome resolvido — nesse caso o
        # antigo é mais informativo e deve ficar.
        if not (looks_like_raw_number(recent_name) and not looks_like_raw_number(old_name)):
            con.execute('update ZWACHATSESSION set ZPARTNERNAME=? where Z_PK=?', (recent_name, dst_chat))
            name_updates += 1

    recent_gi_pk = src_row['ZGROUPINFO']
    if recent_gi_pk:
        recent_gi = con.execute('select ZLASTMESSAGEOWNER,ZSUBJECTTIMESTAMP,ZCREATORJID,ZOWNERJID,ZPICTUREID,ZPICTUREPATH,ZSOURCEJID,ZSUBJECTOWNERJID from src.ZWAGROUPINFO where Z_PK=?', (recent_gi_pk,)).fetchone()
        dst_gi = con.execute('select Z_PK,ZSUBJECTTIMESTAMP,ZPICTUREPATH from ZWAGROUPINFO where ZCHATSESSION=?', (dst_chat,)).fetchone()
        if recent_gi and dst_gi:
            dst_gi_pk = dst_gi['Z_PK']
            recent_subj_ts = recent_gi['ZSUBJECTTIMESTAMP']
            dst_subj_ts = dst_gi['ZSUBJECTTIMESTAMP']
            # Só atualiza se o lado recente for de fato mais novo (evita
            # regredir um assunto/foto quando não há mudança real).
            if recent_subj_ts is not None and (dst_subj_ts is None or recent_subj_ts > dst_subj_ts):
                mapped_owner = None
                if recent_gi['ZLASTMESSAGEOWNER']:
                    mapped_owner = gm_existing_map.get(recent_gi['ZLASTMESSAGEOWNER'])
                    if mapped_owner is None:
                        mapped_owner = mapval('ZWAGROUPMEMBER', recent_gi['ZLASTMESSAGEOWNER'])
                new_pic_path = recent_gi['ZPICTUREPATH'] or dst_gi['ZPICTUREPATH']
                con.execute(
                    'update ZWAGROUPINFO set ZSUBJECTTIMESTAMP=?, ZSUBJECTOWNERJID=?, ZLASTMESSAGEOWNER=coalesce(?,ZLASTMESSAGEOWNER), ZPICTUREID=coalesce(?,ZPICTUREID), ZPICTUREPATH=? where Z_PK=?',
                    (recent_subj_ts, recent_gi['ZSUBJECTOWNERJID'], mapped_owner, recent_gi['ZPICTUREID'], new_pic_path, dst_gi_pk)
                )
                group_info_updates += 1
print('FIX1 partner name updates', name_updates, 'group info updates', group_info_updates)

# ---------------------------------------------------------------------------
# FIX 3 — renumera ZSORT das mensagens migradas para uma conversa já
# existente, continuando a sequência própria da conversa de destino.
# ---------------------------------------------------------------------------
sort_fix_chats = 0
sort_fix_msgs = 0
src_by_dst = collections.defaultdict(list)
for src_chat, dst_chat in chat_existing_map.items():
    src_by_dst[dst_chat].append(src_chat)
for dst_chat, src_list in src_by_dst.items():
    # O mesmo contato pode ter duas conversas no banco recente (número e @lid).
    # Os ZSORT delas não são comparáveis entre si; aí a ordem é pela data.
    sort_by = 'ZSORT' if len(src_list) == 1 else 'ZMESSAGEDATE, ZSORT'
    migrated = con.execute(
        f'select Z_PK, ZSORT from src.ZWAMESSAGE where ZCHATSESSION in ({placeholders(src_list)}) and ZMESSAGEDATE > ? order by {sort_by}',
        (*src_list, cutoff)
    ).fetchall()
    if not migrated:
        continue
    base_sort = con.execute(
        'select coalesce(max(ZSORT),0) from ZWAMESSAGE where ZCHATSESSION=? and Z_PK <= ?',
        (dst_chat, offset_before['ZWAMESSAGE'])
    ).fetchone()[0]
    for i, (src_pk, _old_sort) in enumerate(migrated, start=1):
        new_pk = src_pk + offset['ZWAMESSAGE']
        con.execute('update ZWAMESSAGE set ZSORT=? where Z_PK=?', (base_sort + i, new_pk))
    sort_fix_chats += 1
    sort_fix_msgs += len(migrated)
print('FIX3 chats resequenced', sort_fix_chats, 'messages resequenced', sort_fix_msgs)

# ---------------------------------------------------------------------------
# FIX 4 — recalcula ZMESSAGECOUNTER (o cursor de "próximo ZSORT") de TODAS
# as conversas, sem exceção, como MAX(ZSORT)+1.
# ---------------------------------------------------------------------------
counter_fix = 0
chat_max_sort = con.execute('select ZCHATSESSION, max(ZSORT) from ZWAMESSAGE where ZCHATSESSION is not null group by ZCHATSESSION').fetchall()
for chat_pk, max_sort in chat_max_sort:
    cur = con.execute('update ZWACHATSESSION set ZMESSAGECOUNTER=? where Z_PK=? and (ZMESSAGECOUNTER IS NULL or ZMESSAGECOUNTER != ?)', (max_sort + 1, chat_pk, max_sort + 1))
    counter_fix += cur.rowcount
print('FIX4 chats with ZMESSAGECOUNTER corrected', counter_fix)

# Atualiza os contadores internos do Core Data (Z_PRIMARYKEY) para o maior
# Z_PK realmente usado em cada tabela — senão o WhatsApp pode reusar um PK
# já ocupado na próxima vez que gravar algo.
entity_table = {
    'WABlackListItem': 'ZWABLACKLISTITEM', 'WAChatProperties': 'ZWACHATPROPERTIES',
    'WAChatPushConfig': 'ZWACHATPUSHCONFIG', 'WAChatSession': 'ZWACHATSESSION',
    'WAGroupInfo': 'ZWAGROUPINFO', 'WAGroupMember': 'ZWAGROUPMEMBER',
    'WAGroupMembersChange': 'ZWAGROUPMEMBERSCHANGE', 'WAMediaItem': 'ZWAMEDIAITEM',
    'WAMessage': 'ZWAMESSAGE', 'WAMessageDataItem': 'ZWAMESSAGEDATAITEM',
    'WAMessageInfo': 'ZWAMESSAGEINFO', 'WAProfilePictureItem': 'ZWAPROFILEPICTUREITEM',
    'WAProfilePushName': 'ZWAPROFILEPUSHNAME', 'WAVCardMention': 'ZWAVCARDMENTION',
    'WAZ1PaymentTransaction': 'ZWAZ1PAYMENTTRANSACTION',
}
for name, t in entity_table.items():
    maxpk = con.execute(f'select coalesce(max(Z_PK),0) from {t}').fetchone()[0]
    con.execute('update Z_PRIMARYKEY set Z_MAX=? where Z_NAME=?', (maxpk, name))
con.commit()
con.execute('detach database src')

# --------------------------------------------------------------------------
# Validação embutida — rode sempre; veja validate_backup.py para a
# validação independente (a partir de um backup já montado em disco).
# --------------------------------------------------------------------------
print('integrity', con.execute('pragma integrity_check').fetchone()[0])
for t in ['ZWAMESSAGE', 'ZWACHATSESSION', 'ZWAMEDIAITEM', 'ZWAMESSAGEINFO', 'ZWAMESSAGEDATAITEM', 'ZWAGROUPMEMBER']:
    print(t, con.execute(f'select count(*), min(Z_PK), max(Z_PK) from {t}').fetchone())
print('dates', con.execute("select datetime(min(ZMESSAGEDATE)+978307200,'unixepoch'), datetime(max(ZMESSAGEDATE)+978307200,'unixepoch') from ZWAMESSAGE").fetchone())
print('post cutoff', con.execute('select count(*) from ZWAMESSAGE where ZMESSAGEDATE > ?', (cutoff,)).fetchone()[0])
print('duplicated contactjids', con.execute("select count(*) from (select ZCONTACTJID from ZWACHATSESSION where ZCONTACTJID is not null and ZCONTACTJID != '' group by ZCONTACTJID having count(*)>1)").fetchone()[0])
for name, tb, col, rt in [
    ('msg_chat', 'ZWAMESSAGE', 'ZCHATSESSION', 'ZWACHATSESSION'),
    ('msg_media', 'ZWAMESSAGE', 'ZMEDIAITEM', 'ZWAMEDIAITEM'),
    ('msg_info', 'ZWAMESSAGE', 'ZMESSAGEINFO', 'ZWAMESSAGEINFO'),
    ('media_msg', 'ZWAMEDIAITEM', 'ZMESSAGE', 'ZWAMESSAGE'),
    ('data_msg', 'ZWAMESSAGEDATAITEM', 'ZMESSAGE', 'ZWAMESSAGE'),
]:
    q = f'select count(*) from {tb} x where x.{col} is not null and x.{col} != 0 and not exists (select 1 from {rt} y where y.Z_PK=x.{col})'
    print('orphans', name, con.execute(q).fetchone()[0])

# Checagem de colisão de ZSORT (deve dar 0 depois do FIX 3):
collisions = con.execute("""
    select count(*) from (
        select ZCHATSESSION,
               min(case when ZMESSAGEDATE > :cutoff then ZSORT end) as min_new,
               max(case when ZMESSAGEDATE <= :cutoff then ZSORT end) as max_old
        from ZWAMESSAGE where ZCHATSESSION is not null
        group by ZCHATSESSION
        having min_new is not null and max_old is not null and min_new <= max_old
    )
""", {'cutoff': cutoff}).fetchone()[0]
print('ZSORT collisions remaining', collisions)
print('ZSORT repeated among new messages', con.execute('select count(*) from (select 1 from ZWAMESSAGE where ZMESSAGEDATE > ? and ZCHATSESSION is not null group by ZCHATSESSION, ZSORT having count(*) > 1)', (cutoff,)).fetchone()[0])

# Checagem do cursor ZMESSAGECOUNTER (deve dar 0 depois do FIX 4):
counter_mismatches = con.execute("""
    select count(*) from ZWACHATSESSION s
    join (select ZCHATSESSION, max(ZSORT) as max_sort from ZWAMESSAGE group by ZCHATSESSION) m
      on m.ZCHATSESSION = s.Z_PK
    where s.ZMESSAGECOUNTER != m.max_sort + 1
""").fetchone()[0]
print('ZMESSAGECOUNTER mismatches remaining', counter_mismatches)

con.close()
print('OUT', OUT_DB)
