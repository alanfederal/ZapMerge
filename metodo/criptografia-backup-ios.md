---
title: Criptografia de backup do iOS
tags:
  - metodo
  - criptografia
  - ios
status: validado
---

# Criptografia de backup do iOS

Como abrir e regravar um backup local criptografado do iOS (o formato que
o iTunes/Apple Devices/Finder criam em `~/Apple/MobileSync/Backup/<UDID>/`),
sem precisar de nenhuma ferramenta da Apple — só Python + a biblioteca
`cryptography`.

Implementado em [lib_ios_backup_crypto.py](../scripts/lib_ios_backup_crypto.py).

> [!NOTE]
> **Por que isso é necessário**
> Não existe função oficial da Apple ou do WhatsApp para mesclar dois
> históricos de conversa. A única forma de fazer isso é editar diretamente
> o banco de dados dentro do backup — o que exige primeiro conseguir abrir
> e regravar esse backup.

## Estrutura de um backup

```text
<UDID>/
├── Info.plist        ← metadados (nome do aparelho, telefone, "Display Name")
├── Status.plist       ← estado do backup (finished/etc.)
├── Manifest.plist     ← keybag + ManifestKey (a chave-mestra do backup)
├── Manifest.db        ← SQLite criptografado: índice de TODOS os arquivos
└── 00/ 01/ .. ff/      ← arquivos físicos, um por `fileID`, organizados
                          pelos 2 primeiros caracteres do fileID
```

O `Manifest.db` é o mapa: relaciona `fileID` (nome físico do arquivo) →
`domain` + `relativePath` (o que aquele arquivo representa, ex:
`AppDomainGroup-group.net.whatsapp.WhatsApp.shared` /
`ChatStorage.sqlite`) → metadados de criptografia por arquivo.

## Passo a passo para abrir

1. **Ler `Manifest.plist`** — contém o `BackupKeyBag` (bytes brutos) e a
   `ManifestKey` (bytes brutos).
2. **Parsear o keybag** — formato TLV simples: tag de 4 bytes (ASCII) +
   tamanho de 4 bytes (big-endian) + valor. Tags relevantes:
   - `SALT`, `ITER` — para a 2ª rodada de PBKDF2
   - `DPSL`, `DPIC` — para a 1ª rodada de PBKDF2 (specific to iOS 10.2+)
   - `CLAS` — a "classe de proteção" (um inteiro pequeno, tipicamente 1-11)
   - `WPKY` — a class key envolta (wrapped) daquela classe
3. **Derivar a chave a partir da senha** (duas rodadas de PBKDF2 em
   cascata):
   ```python
   x   = PBKDF2-HMAC-SHA256(senha, DPSL, DPIC, 32 bytes)
   kek = PBKDF2-HMAC-SHA1(x, SALT, ITER, 32 bytes)
   ```
4. **Desembrulhar as class keys** com `aes_key_unwrap(kek, WPKY)` (RFC 3394
   — AES Key Wrap) para cada classe presente no keybag.
5. **Desembrulhar a `ManifestKey`** — os 4 primeiros bytes dizem qual
   classe usar; o resto é a chave envolta.
6. **Decifrar o `Manifest.db`** com AES-CBC, IV zero, usando a
   `ManifestKey`. O resultado já é um SQLite válido (com um pouco de
   padding PKCS7 no final, que o próprio SQLite ignora).

> [!WARNING]
> **IV zero é intencional**
> A Apple usa IV zero em todo esse esquema porque cada chave (por arquivo,
> por manifest) já é única — não é um erro de implementação, é como o
> formato funciona de fato.

## Decifrar um arquivo individual (ex: `ChatStorage.sqlite`)

1. No `Manifest.db` já decifrado, `SELECT fileID, file FROM Files WHERE
   domain=? AND relativePath=?`.
2. A coluna `file` é um blob **NSKeyedArchiver** (plist binário usado pelo
   Core Data para serializar objetos Objective-C) — precisa resolver
   referências `$class`/`UID` pra virar um dict legível. Dele se extrai:
   `ProtectionClass` (int) e `EncryptionKey` (bytes: 4 bytes de classe +
   chave envolta).
3. Desembrulhar a chave do arquivo com a class key correspondente.
4. Ler o arquivo físico em `<fileID[:2]>/<fileID>` e decifrar com AES-CBC
   IV zero, cortando pro tamanho declarado em `Size` (o arquivo cifrado tem
   padding).

## Regravar um arquivo (ex: trocar o `ChatStorage.sqlite`)

O caminho inverso: gerar uma chave AES nova (`secrets.token_bytes(32)`),
cifrar o novo conteúdo, envolver a chave nova com a class key, substituir o
campo `EncryptionKey.NS.data` no blob NSKeyedArchiver, atualizar `Size` /
`LastModified` / `ProtectionClass` no mesmo blob, gravar o arquivo físico
cifrado, e fazer `UPDATE Files SET file=? WHERE fileID=?` no `Manifest.db`
com o blob novo. No final, recriptografar o `Manifest.db` inteiro (mesma
`ManifestKey`, AES-CBC).

Implementado em [assemble_backup.py](../scripts/assemble_backup.py).

> [!CAUTION]
> **Nunca escreva direto no backup original**
> Sempre copie a pasta inteira do backup pra um lugar novo antes de rodar
> qualquer script de escrita. `robocopy /MIR /COPY:DAT /DCOPY:DAT` no
> Windows preserva timestamps e atributos; `rsync -a` no Linux/macOS.

## Restauração

A restauração em si (pegar essa pasta de backup montada e mandar de volta
pro aparelho) não precisa de nenhum código nosso — é feita pelo
**Apple Devices** (app da Microsoft Store que substituiu o iTunes no
Windows) ou pelo Finder (macOS), escolhendo a pasta pelo "Display Name"
gravado no `Info.plist`.

> [!TIP]
> **iTunes clássico às vezes falha com "iPhone desconectado"**
> Isso já foi visto neste projeto com o iTunes (Win32) especificamente —
> não com o Apple Devices. Não é um problema do método de mesclagem, é uma
> instabilidade conhecida do iTunes antigo no Windows com pastas de backup
> montadas manualmente. Se acontecer, tente o Apple Devices em vez do
> iTunes antes de recorrer a ferramentas externas como o `idevicebackup2`
> (libimobiledevice) — que reimplementa o mesmo protocolo por engenharia
> reversa e serve como plano B, mas não foi necessário neste projeto.

## Ver também

- [schema-whatsapp-coredata](schema-whatsapp-coredata.md)
- [algoritmo-de-mesclagem](algoritmo-de-mesclagem.md)
- [bugs-encontrados](bugs-encontrados.md)
