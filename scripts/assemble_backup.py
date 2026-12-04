# -*- coding: utf-8 -*-
"""
assemble_backup.py — dado um backup do iOS já copiado (`BACKUP_DIR`, uma
CÓPIA, nunca o backup original), substitui o `ChatStorage.sqlite` do
WhatsApp por um banco mesclado (ver `merge_dedup.py`) e recriptografa o
`Manifest.db`, deixando o backup pronto para restaurar via Apple
Devices/iTunes/Finder.

IMPORTANTE: nunca rode isto direto num backup original. Sempre copie a
pasta inteira primeiro (`robocopy /MIR /COPY:DAT /DCOPY:DAT` no Windows,
`rsync -a` no Linux/macOS) para uma pasta nova, e aponte BACKUP_DIR pra
essa cópia.

Requer: `pip install cryptography`
"""
import sqlite3
import getpass
import os
import pathlib
import sys
import sqlite3 as _sqlite3  # noqa: F401 (mantido explícito por clareza)

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from lib_ios_backup_crypto import (  # noqa: E402
    open_backup, decrypt_manifest_db, encrypt_manifest_db,
    meta_from_blob, build_replacement_file_entry,
)

# --------------------------------------------------------------------------
# CONFIG — ajuste para o seu caso
# --------------------------------------------------------------------------
# Senha do backup: nunca escrita aqui, para não ir parar num commit por engano.
PASSWORD = os.environ.get('ZAPMERGE_BACKUP_PASSWORD') or getpass.getpass('Senha do backup do iPhone: ')
BACKUP_DIR = pathlib.Path(r'C:\caminho\para\copia_do_backup')
NEW_CHATSTORAGE = pathlib.Path(r'C:\caminho\para\saida\ChatStorage.sqlite')  # gerado pelo merge_dedup.py
# Domínio do WhatsApp NORMAL (não confundir com WhatsAppSMB, que é o Business):
DOMAIN = 'AppDomainGroup-group.net.whatsapp.WhatsApp.shared'
# --------------------------------------------------------------------------

sys.stdout.reconfigure(encoding='utf-8')

class_keys, manifest_key = open_backup(BACKUP_DIR, PASSWORD)
manifest_plain = decrypt_manifest_db(BACKUP_DIR, manifest_key)

# sqlite3 não abre bytes em memória diretamente — usa um arquivo temporário.
import tempfile

tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.db')
tmp.write(manifest_plain)
tmp.close()

con = sqlite3.connect(tmp.name)
print('manifest before', con.execute('pragma integrity_check').fetchone()[0])

row = con.execute(
    'select fileID, file from Files where domain=? and relativePath=?',
    (DOMAIN, 'ChatStorage.sqlite'),
).fetchone()
if row is None:
    raise RuntimeError(f'ChatStorage.sqlite não encontrado no domínio {DOMAIN} — confira se é o backup certo')
file_id, blob = row

arch, meta = meta_from_blob(blob)
new_data = NEW_CHATSTORAGE.read_bytes()
new_blob, size, encrypted_bytes = build_replacement_file_entry(arch, meta, class_keys, new_data)

# Grava o arquivo físico criptografado no caminho por fileID (2 primeiros
# caracteres = subpasta, como o iOS organiza).
out_path = BACKUP_DIR / file_id[:2] / file_id
out_path.write_bytes(encrypted_bytes)

con.execute('update Files set file=? where fileID=?', (new_blob, file_id))
con.commit()
print('manifest after', con.execute('pragma integrity_check').fetchone()[0])
con.close()

(BACKUP_DIR / 'Manifest.db').write_bytes(encrypt_manifest_db(pathlib.Path(tmp.name).read_bytes(), manifest_key))
os.unlink(tmp.name)

print('replaced ChatStorage.sqlite bytes', size)
print('DONE', BACKUP_DIR)
print()
print('Próximo passo: rode validate_backup.py apontando pra esta mesma pasta')
print('para confirmar, a partir do disco, que tudo ficou consistente.')
