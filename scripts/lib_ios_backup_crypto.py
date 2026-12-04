# -*- coding: utf-8 -*-
"""
lib_ios_backup_crypto.py — funções compartilhadas para abrir e escrever em
backups criptografados do iOS (formato usado por iTunes/Apple Devices/
Finder), reimplementando o essencial do protocolo em Python puro + a
biblioteca `cryptography`.

Veja `../metodo/criptografia-backup-ios.md` para a explicação completa de
cada etapa (keybag, PBKDF2, AES key-wrap, AES-CBC).

Requer: `pip install cryptography`
"""
import plistlib
import struct
import hashlib
import io
from cryptography.hazmat.primitives.keywrap import aes_key_wrap, aes_key_unwrap
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend


def resolve(obj, objects):
    """Resolve um objeto NSKeyedArchiver (plist binário usado pelo Core
    Data/iOS) seguindo referências $class/UID até virar dict/list puro."""
    if isinstance(obj, plistlib.UID):
        return resolve(objects[obj.data], objects)
    if isinstance(obj, dict):
        return {k: resolve(v, objects) for k, v in obj.items() if k != '$class'}
    if isinstance(obj, list):
        return [resolve(v, objects) for v in obj]
    return obj


def parse_keybag(data):
    """Faz o parsing do BackupKeyBag (formato TLV: tag de 4 bytes + tamanho
    de 4 bytes + valor) em: atributos gerais (SALT, ITER, DPSL, DPIC) e um
    dict de class keys por classe de proteção (CLAS -> {WPKY, ...})."""
    attrs = {}
    class_keys = {}
    cur = None
    i = 0
    while i + 8 <= len(data):
        tag = data[i:i + 4].decode('ascii', 'replace')
        ln = struct.unpack('>I', data[i + 4:i + 8])[0]
        val = data[i + 8:i + 8 + ln]
        i += 8 + ln
        ival = struct.unpack('>I', val)[0] if ln == 4 else val
        if tag == 'UUID':
            if cur is None and 'UUID' not in attrs:
                attrs[tag] = val
            else:
                if cur and 'CLAS' in cur:
                    class_keys[cur['CLAS'] & 0xf] = cur
                cur = {'UUID': val}
        elif tag in ('CLAS', 'WRAP', 'KTYP', 'WPKY', 'PBKY'):
            if cur is None:
                cur = {}
            cur[tag] = ival
        else:
            attrs[tag] = ival
    if cur and 'CLAS' in cur:
        class_keys[cur['CLAS'] & 0xf] = cur
    return attrs, class_keys


def aes_cbc(data, key, decrypt=False):
    """AES-CBC com IV zero — é assim que o iOS criptografa Manifest.db e os
    arquivos individuais do backup (a chave por-arquivo já é única, então
    IV zero é seguro no design da Apple aqui)."""
    ctx = Cipher(algorithms.AES(key), modes.CBC(b'\0' * 16), backend=default_backend())
    c = ctx.decryptor() if decrypt else ctx.encryptor()
    return c.update(data) + c.finalize()


def open_backup(backup_dir, password):
    """Abre um backup: lê Manifest.plist, desembrulha as class keys com a
    senha, e desembrulha a ManifestKey (usada para decifrar Manifest.db).
    Retorna (class_keys: {classe: chave AES}, manifest_key: bytes)."""
    m = plistlib.load(open(backup_dir / 'Manifest.plist', 'rb'))
    attrs, class_keys_raw = parse_keybag(m['BackupKeyBag'])
    pw = password.encode()
    # Duas rodadas de PBKDF2 em cascata — é assim que o iOS deriva a chave
    # de desembrulho (KEK) a partir da senha do backup.
    x = hashlib.pbkdf2_hmac('sha256', pw, attrs['DPSL'], attrs['DPIC'], 32)
    kek = hashlib.pbkdf2_hmac('sha1', x, attrs['SALT'], attrs['ITER'], 32)
    class_keys = {c: aes_key_unwrap(kek, ck['WPKY']) for c, ck in class_keys_raw.items() if 'WPKY' in ck}
    mk = m['ManifestKey']
    # Os 4 primeiros bytes da ManifestKey dizem qual classe de proteção
    # desembrulha o resto.
    manifest_key = aes_key_unwrap(class_keys[struct.unpack('<I', mk[:4])[0]], mk[4:])
    return class_keys, manifest_key


def decrypt_manifest_db(backup_dir, manifest_key):
    """Retorna os bytes do Manifest.db decifrado (ainda com padding PKCS7
    implícito do backup — o SQLite ignora bytes de padding no final)."""
    return aes_cbc((backup_dir / 'Manifest.db').read_bytes(), manifest_key, True)


def encrypt_manifest_db(plain_bytes, manifest_key):
    """Recriptografa o Manifest.db (com padding até múltiplo de 16 bytes)."""
    pad = (-len(plain_bytes)) % 16
    if pad:
        plain_bytes += b'\0' * pad
    return aes_cbc(plain_bytes, manifest_key, False)


def decrypt_file(backup_dir, file_id, protection_class, encryption_key_wrapped, class_keys, declared_size):
    """Decifra um arquivo do backup a partir da entrada 'Files' do
    Manifest.db (fileID + metadados NSKeyedArchiver)."""
    fkey = aes_key_unwrap(class_keys[protection_class], encryption_key_wrapped[4:])
    enc_path = backup_dir / file_id[:2] / file_id
    plain = aes_cbc(enc_path.read_bytes(), fkey, True)
    return plain[:declared_size]


def build_replacement_file_entry(arch, meta, class_keys, data, protection_class=None):
    """Gera os bytes para substituir uma entrada 'Files' do Manifest.db por
    um novo conteúdo (`data`), com uma chave AES nova gerada na hora.
    `arch`/`meta` vêm de `meta_from_blob` na entrada original — reaproveita
    a mesma classe de proteção a menos que `protection_class` seja passado.
    Retorna (blob_do_plist_novo, tamanho_em_bytes)."""
    import secrets
    import time

    pc = protection_class if protection_class is not None else meta.get('ProtectionClass', 3)
    fkey = secrets.token_bytes(32)
    size = len(data)
    pad = (-size) % 16
    enc = aes_cbc(data + (b'\0' * pad if pad else b''), fkey, False)

    wrapped = struct.pack('<I', pc) + aes_key_wrap(class_keys[pc], fkey)
    replaced = False
    for obj in arch['$objects']:
        if isinstance(obj, dict) and 'NS.data' in obj and isinstance(obj['NS.data'], (bytes, bytearray)):
            obj['NS.data'] = wrapped
            replaced = True
            break
    if not replaced:
        raise RuntimeError('slot EncryptionKey.NS.data não encontrado no plist da entrada Files')

    root = arch['$objects'][arch['$top']['root'].data]
    now = int(time.time())
    root['Size'] = size
    root['LastModified'] = now
    root['LastStatusChange'] = now
    root['ProtectionClass'] = pc

    return plistlib.dumps(arch, fmt=plistlib.FMT_BINARY), size, enc


def meta_from_blob(blob):
    """Faz o parsing do blob NSKeyedArchiver de uma linha `Files.file` do
    Manifest.db. Retorna (arch bruto — precisa pra reserializar depois,
    meta resolvido — dict legível com ProtectionClass/Size/EncryptionKey)."""
    arch = plistlib.load(io.BytesIO(blob))
    return arch, resolve(arch['$top']['root'], arch['$objects'])
