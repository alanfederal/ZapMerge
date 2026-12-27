# -*- coding: utf-8 -*-
"""
validate_backup.py — reabre um backup do ZERO a partir do disco (nunca
confia em nada que ficou "em memória" da montagem) e valida:

- integridade do Manifest.db e do ChatStorage.sqlite extraído
- ausência de conversas duplicadas
- ausência de órfãos (mensagem sem chat, mídia sem mensagem, etc.)
- ausência de colisão de ZSORT entre mensagens antigas/recentes na mesma
  conversa (o bug do FIX 3 em merge_dedup.py)
- ausência de descompasso em ZMESSAGECOUNTER (o bug do FIX 4)

Isto é uma condição NECESSÁRIA mas não SUFICIENTE: só o teste real,
restaurando no aparelho e usando o WhatsApp (inclusive mandando/recebendo
mensagem nova), confirma que está tudo certo de fato. Ver
`../metodo/bugs-encontrados.md` — dois dos quatro bugs encontrados neste
projeto só apareciam com uso real do app, nunca nesta validação estática.

Requer: `pip install cryptography`
"""
import sqlite3
import getpass
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from lib_ios_backup_crypto import open_backup, decrypt_manifest_db, meta_from_blob, decrypt_file  # noqa: E402

# --------------------------------------------------------------------------
# CONFIG — ajuste para o seu caso
# --------------------------------------------------------------------------
# Senha do backup: nunca escrita aqui, para não ir parar num commit por engano.
PASSWORD = os.environ.get('ZAPMERGE_BACKUP_PASSWORD') or getpass.getpass('Senha do backup do iPhone: ')
BACKUP_DIR = pathlib.Path(r'C:\caminho\para\backup_montado')
DOMAIN = 'AppDomainGroup-group.net.whatsapp.WhatsApp.shared'
EXTRACT_TO = pathlib.Path(r'C:\caminho\para\validacao\ChatStorage.sqlite')
CUTOFF_UNIXEPOCH = None  # opcional: timestamp Core Data (segundos desde 2001-01-01) do corte antigo/recente, para checar colisão de ZSORT
# --------------------------------------------------------------------------

sys.stdout.reconfigure(encoding='utf-8')
EXTRACT_TO.parent.mkdir(parents=True, exist_ok=True)

class_keys, manifest_key = open_backup(BACKUP_DIR, PASSWORD)
manifest_plain = decrypt_manifest_db(BACKUP_DIR, manifest_key)
tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.db')
tmp.write(manifest_plain)
tmp.close()

mcon = sqlite3.connect(tmp.name)
print('Manifest.db integrity:', mcon.execute('pragma integrity_check').fetchone()[0])
row = mcon.execute('select fileID, file from Files where domain=? and relativePath=?', (DOMAIN, 'ChatStorage.sqlite')).fetchone()
file_id, blob = row
arch, meta = meta_from_blob(blob)
plain = decrypt_file(BACKUP_DIR, file_id, meta['ProtectionClass'], meta['EncryptionKey']['NS.data'], class_keys, meta['Size'])
EXTRACT_TO.write_bytes(plain)
mcon.close()
os.unlink(tmp.name)
print('extracted bytes:', len(plain), 'declared size:', meta['Size'])

con = sqlite3.connect(f"file:{EXTRACT_TO}?mode=ro", uri=True)
print('ChatStorage.sqlite integrity:', con.execute('pragma integrity_check').fetchone()[0])
print('messages:', con.execute('select count(*) from ZWAMESSAGE').fetchone()[0])
print('sessions:', con.execute('select count(*) from ZWACHATSESSION').fetchone()[0])
print('dates:', con.execute("select datetime(min(ZMESSAGEDATE)+978307200,'unixepoch'), datetime(max(ZMESSAGEDATE)+978307200,'unixepoch') from ZWAMESSAGE").fetchone())
print('duplicated contactjids (fora @status):', con.execute(
    "select count(*) from (select ZCONTACTJID from ZWACHATSESSION where ZCONTACTJID is not null and ZCONTACTJID != '' and ZCONTACTJID not like '%@status' group by ZCONTACTJID having count(*)>1)"
).fetchone()[0])
# O mesmo contato pode ter duas conversas com JID diferente (número e @lid);
# a checagem acima não vê isso. Homônimos também aparecem aqui: conferir à mão.
print('same name in phone + @lid chats (REVISAR):', con.execute(
    "select count(*) from (select ZPARTNERNAME from ZWACHATSESSION where coalesce(ZPARTNERNAME,'') != '' group by ZPARTNERNAME having sum(ZCONTACTJID like '%@s.whatsapp.net') > 0 and sum(ZCONTACTJID like '%@lid') > 0)"
).fetchone()[0])

for name, tb, col, rt in [
    ('msg_chat', 'ZWAMESSAGE', 'ZCHATSESSION', 'ZWACHATSESSION'),
    ('msg_media', 'ZWAMESSAGE', 'ZMEDIAITEM', 'ZWAMEDIAITEM'),
    ('msg_info', 'ZWAMESSAGE', 'ZMESSAGEINFO', 'ZWAMESSAGEINFO'),
    ('media_msg', 'ZWAMEDIAITEM', 'ZMESSAGE', 'ZWAMESSAGE'),
    ('data_msg', 'ZWAMESSAGEDATAITEM', 'ZMESSAGE', 'ZWAMESSAGE'),
]:
    q = f'select count(*) from {tb} x where x.{col} is not null and x.{col} != 0 and not exists (select 1 from {rt} y where y.Z_PK=x.{col})'
    print('orphans', name, con.execute(q).fetchone()[0])

if CUTOFF_UNIXEPOCH is not None:
    rows = con.execute("""
        select ZCHATSESSION,
               min(case when ZMESSAGEDATE > :cutoff then ZSORT end) as min_new_sort,
               max(case when ZMESSAGEDATE <= :cutoff then ZSORT end) as max_old_sort
        from ZWAMESSAGE where ZCHATSESSION is not null
        group by ZCHATSESSION
        having min_new_sort is not null and max_old_sort is not null
    """, {'cutoff': CUTOFF_UNIXEPOCH}).fetchall()
    collisions = [r for r in rows if r[1] <= r[2]]
    print('chats with old+new messages:', len(rows), '  remaining ZSORT collisions:', len(collisions))

counter_mismatches = con.execute("""
    select count(*) from ZWACHATSESSION s
    join (select ZCHATSESSION, max(ZSORT) as max_sort from ZWAMESSAGE group by ZCHATSESSION) m
      on m.ZCHATSESSION = s.Z_PK
    where s.ZMESSAGECOUNTER != m.max_sort + 1
""").fetchone()[0]
print('ZMESSAGECOUNTER mismatches (cursor de proxima mensagem):', counter_mismatches)

con.close()
print()
print('OUT', EXTRACT_TO)
