# -*- coding: utf-8 -*-
"""Teste do merge_dedup.py com dois bancos fictícios. Uso: python scripts/test_merge_dedup.py"""
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile

SCRIPT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).with_name('merge_dedup.py'))
MANY = 260_000  # acima do limite de variáveis por consulta do SQLite

SCHEMA = """
create table ZWACHATSESSION (Z_PK integer primary key, ZCONTACTJID, ZPARTNERNAME, ZLASTMESSAGEDATE, ZLASTMESSAGETEXT, ZLASTMESSAGE, ZMESSAGECOUNTER, ZUNREADCOUNT, ZSAVEDINPUT, ZGROUPINFO, ZPROPERTIES);
create table ZWAMESSAGE (Z_PK integer primary key, ZCHATSESSION, ZLASTSESSION, ZMESSAGEDATE, ZSORT, ZTEXT, ZMEDIAITEM, ZMESSAGEINFO, ZGROUPMEMBER, ZPARENTMESSAGE);
create table ZWAMEDIAITEM (Z_PK integer primary key, ZMESSAGE);
create table ZWAMESSAGEINFO (Z_PK integer primary key, ZMESSAGE);
create table ZWAMESSAGEDATAITEM (Z_PK integer primary key, ZMESSAGE);
create table ZWAGROUPMEMBER (Z_PK integer primary key, ZCHATSESSION, ZRECENTGROUPCHAT, ZMEMBERJID);
create table ZWAGROUPINFO (Z_PK integer primary key, ZCHATSESSION, ZLASTMESSAGEOWNER, ZSUBJECTTIMESTAMP, ZCREATORJID, ZOWNERJID, ZPICTUREID, ZPICTUREPATH, ZSOURCEJID, ZSUBJECTOWNERJID);
create table ZWACHATPROPERTIES (Z_PK integer primary key, ZCHATSESSION);
create table ZWAVCARDMENTION (Z_PK integer primary key, ZMEDIAITEM);
create table ZWAPROFILEPICTUREITEM (Z_PK integer primary key, ZJID);
create table ZWABLACKLISTITEM (Z_PK integer primary key);
create table ZWACHATPUSHCONFIG (Z_PK integer primary key);
create table ZWAGROUPMEMBERSCHANGE (Z_PK integer primary key);
create table ZWAPROFILEPUSHNAME (Z_PK integer primary key);
create table ZWAZ1PAYMENTTRANSACTION (Z_PK integer primary key);
create table Z_PRIMARYKEY (Z_NAME, Z_MAX);
"""


def make(path, chats, msgs):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany('insert into ZWACHATSESSION (Z_PK,ZCONTACTJID,ZPARTNERNAME,ZLASTMESSAGEDATE,ZLASTMESSAGETEXT,ZMESSAGECOUNTER) values (?,?,?,?,?,?)', chats)
    con.executemany('insert into ZWAMESSAGE (ZCHATSESSION,ZMESSAGEDATE,ZSORT,ZTEXT) values (?,?,?,?)', msgs)
    con.commit()
    con.close()


def run(tmp, old, new, out):
    src = SCRIPT.read_text(encoding='utf-8')
    for name, path in (('OLD_DB', old), ('NEW_DB', new), ('OUT_DB', out)):
        src = re.sub(rf"^{name} = .*$", lambda _: f'{name} = pathlib.Path({str(path)!r})', src, flags=re.M)
    script = tmp / 'merge.py'
    script.write_text(src, encoding='utf-8')
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding='utf-8')


def check(label, ok):
    print('ok   ' if ok else 'FALHA', label)
    return ok


with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    old, new, out = tmp / 'old.sqlite', tmp / 'new.sqlite', tmp / 'out.sqlite'
    make(old, [(1, '111@s.whatsapp.net', 'Ana', 100, 'a2', 3), (2, '222@s.whatsapp.net', 'Bia Souza', 90, 'b1', 2)],
         [(1, 50, 1, 'a1'), (1, 100, 2, 'a2'), (2, 90, 1, 'b1')])
    # Ana aparece no banco recente pelo número E pelo @lid; Bia, só pelo @lid e com outro nome.
    make(new, [(1, '111@s.whatsapp.net', 'Ana', 210, 'a5', 3), (2, '999@lid', 'Ana', 200, 'a4', 2), (3, '888@lid', 'Bia', 220, 'b2', 2)],
         [(1, 190, 1, 'a3'), (1, 210, 2, 'a5'), (2, 200, 1, 'a4'), (3, 220, 1, 'b2')])
    r = run(tmp, old, new, out)
    con = sqlite3.connect(out)
    results = [check('mescla roda', r.returncode == 0)]
    ana = con.execute('select ZTEXT, ZSORT from ZWAMESSAGE where ZCHATSESSION=1 order by ZSORT, Z_PK').fetchall()
    results += [
        check('número e @lid da mesma pessoa: sequência sem posição repetida', ana == [(f'a{i}', i) for i in range(1, 6)]),
        check('última mensagem é a mais recente', con.execute('select ZLASTMESSAGETEXT from ZWACHATSESSION where Z_PK=1').fetchone()[0] == 'a5'),
        check('cursor = MAX(ZSORT)+1', con.execute('select ZMESSAGECOUNTER from ZWACHATSESSION where Z_PK=1').fetchone()[0] == 6),
        check('conversa @lid sem par é avisada', '888@lid' in r.stdout),
    ]
    con.close()

    before = old.read_bytes()
    run(tmp, old, new, old)
    results.append(check('saída igual à entrada não apaga o banco antigo', old.exists() and old.read_bytes() == before))

    big = tmp / 'big.sqlite'
    make(big, [(1, '111@s.whatsapp.net', 'Ana', 100 + MANY, 'x', MANY + 1)], ((1, 100 + i, i, 'x') for i in range(1, MANY + 1)))
    if not old.exists():
        old.write_bytes(before)
    results.append(check(f'{MANY} mensagens novas', run(tmp, old, big, out).returncode == 0))

sys.exit(not all(results))
