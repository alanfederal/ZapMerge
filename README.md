# ZapMerge

**English** · [Português](README.pt-BR.md)

Merge the WhatsApp history of two iPhones into one, without losing messages,
duplicating chats or breaking WhatsApp's internal message order.

## The problem

You switched iPhones and your WhatsApp history ended up split: the old phone
has years of chats, the new one has the recent weeks (sometimes with a detour
through WhatsApp Business). Neither Apple nor WhatsApp offers a way to combine
them. The only route is to edit the database that lives inside the encrypted
iOS backup.

This repository documents a method that was restored successfully on one
real case, and ships the scripts that do it. One problem is still open: see
[Known limitation](#known-limitation).

**iPhone to iPhone only.** Android keeps WhatsApp in a different database
(`msgstore.db`) with its own backup format, so it is not supported. An
Android port would be a welcome contribution.

> [!IMPORTANT]
> This is reverse engineering of an undocumented format. It is not affiliated
> with Apple or WhatsApp/Meta. It worked on the tested case (iOS 26.x, regular
> WhatsApp, not Business, on both phones), but WhatsApp's internal schema
> changes between versions. **Always keep your original backups and test
> before trusting the result.** Use at your own risk.

## How it works

1. Open both encrypted iOS backups (backup password plus the keybag in
   `Manifest.plist`) and extract `ChatStorage.sqlite`, the SQLite database
   where WhatsApp keeps everything, from each one.
2. Merge the two databases: the older one is the base, and only messages
   after the cutoff date are imported from the newer one. Duplicate chats are
   detected and joined (contacts that moved to WhatsApp's `@lid` identity show
   up with a different JID in each backup).
3. Fix three problems that only appear *after* a real restore. See
   [`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md).
4. Write the merged `ChatStorage.sqlite` into a copy of the backup and
   re-encrypt `Manifest.db`.
5. Restore that copy to the target phone (Apple Devices, Finder or iTunes) as
   a normal local backup.

## The most interesting finding

`ZWAMESSAGE.ZSORT`, the field WhatsApp uses to order messages in a chat,
restarts at 1 **in every chat separately**. It has nothing to do with dates or
with the row's primary key. And `ZWACHATSESSION.ZMESSAGECOUNTER`, despite its
name, is not a message count: it is exactly `MAX(ZSORT) + 1` for that chat,
the cursor WhatsApp uses to place the *next* new message.

Neither fact is documented anywhere. Both were found only by comparing
untouched original databases, and the second one only surfaced when sending a
real new message after restoring. No static SQLite check (integrity, counts,
orphan rows) catches it.

## Usage

Requirements: Python 3.10+ and the `cryptography` package
(`pip install cryptography`). No Apple tooling needed.

```bash
git clone https://github.com/Alanfederal/ZapMerge.git
cd ZapMerge

# 1. Make local, encrypted backups of both iPhones and COPY them somewhere new.
# 2. Extract the two ChatStorage.sqlite files (see metodo/criptografia-backup-ios.md).
# 3. Edit the CONFIG section at the top of each script with your paths.
#    The backup password is asked at run time (or read from
#    ZAPMERGE_BACKUP_PASSWORD); never write it into a script.
python scripts/merge_dedup.py       # builds the merged ChatStorage.sqlite
python scripts/assemble_backup.py   # puts it into a COPY of the backup and re-encrypts
python scripts/validate_backup.py   # validates from disk, before you restore
```

> [!WARNING]
> Never run `assemble_backup.py` on your original backup. Always copy the whole
> backup folder somewhere new first.

## Documentation

The detailed method notes are in Portuguese for now. Translations are welcome.

| Doc | What it covers |
|---|---|
| [`metodo/criptografia-backup-ios.md`](metodo/criptografia-backup-ios.md) | Opening and rewriting an encrypted iOS backup |
| [`metodo/schema-whatsapp-coredata.md`](metodo/schema-whatsapp-coredata.md) | The WhatsApp tables that matter for merging |
| [`metodo/algoritmo-de-mesclagem.md`](metodo/algoritmo-de-mesclagem.md) | The merge algorithm step by step |
| [`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md) | **Recommended reading:** the bugs that only show up after a real restore, and how each was found |

`scripts/lib_ios_backup_crypto.py` is a standalone module for opening and
re-encrypting iOS backups, useful beyond WhatsApp.

## Known limitation

Months after the restore, the tested phone shows two chats for the same
person: the old one and the current one. The cause is not confirmed; the
likely suspect is WhatsApp's move from phone numbers to `@lid` identities.
`merge_dedup.py` now prints a `REVISAR` (review) line for every chat it
joined by name only or could not match. Details in
[`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md).

## Status and contributing

The method was restored on one real case, with the limitation above. Help is
welcome with:

- Testing other iOS and WhatsApp versions and reporting schema differences.
- Handling WhatsApp Business ↔ regular WhatsApp more robustly.
- Better duplicate detection for ambiguous chats (today they stay separate).
- A friendlier interface (CLI or app) on top of the scripts.
- English translations of the method notes.
- An Android version (`msgstore.db`).

Open an issue or a pull request. If this saved your chats, a star or a note
in an issue is appreciated.

## Author

[Alanfederal](https://github.com/Alanfederal)

## License

MIT. See [`LICENSE`](LICENSE).
