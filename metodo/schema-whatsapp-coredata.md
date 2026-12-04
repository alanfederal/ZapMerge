---
title: Schema do WhatsApp (Core Data / ChatStorage.sqlite)
tags:
  - metodo
  - whatsapp
  - sqlite
status: validado
---

# Schema do WhatsApp (Core Data / ChatStorage.sqlite)

O WhatsApp no iOS guarda tudo num único SQLite gerado pelo Core Data da
Apple, em `AppDomainGroup-group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite`
(WhatsApp normal) ou `...WhatsAppSMB.shared/...` (Business — domínio
diferente, não confundir).

> [!TIP]
> **Descobrir o schema de qualquer tabela**
> `PRAGMA table_info(NOME_DA_TABELA);` no próprio banco. O schema muda
> entre versões do WhatsApp — confira sempre antes de assumir que uma
> coluna existe.

## Tabelas principais

| Tabela | O que guarda |
|---|---|
| `ZWACHATSESSION` | uma linha por conversa (1:1, grupo ou `@status`) |
| `ZWAMESSAGE` | uma linha por mensagem |
| `ZWAMEDIAITEM` | anexos: foto, vídeo, áudio, documento, thumbnail |
| `ZWAMESSAGEINFO` | recibo de entrega/leitura (blob binário) |
| `ZWAMESSAGEDATAITEM` | itens auxiliares: prévia de link, item de busca |
| `ZWAGROUPINFO` | metadados extra de grupo (assunto, criador, foto) |
| `ZWAGROUPMEMBER` | membros de cada grupo |
| `ZWAPROFILEPUSHNAME` | nome de exibição enviado pelo contato (por JID) |
| `ZWAPROFILEPICTUREITEM` | referência à foto de perfil (por JID) |
| `Z_PRIMARYKEY` | contador interno do Core Data — o próximo `Z_PK` livre por entidade |

## `Z_PK` — a chave primária do Core Data

Todo `Z_PK` é único **dentro do arquivo `.sqlite`**, mas **não** tem
nenhuma relação com data/hora — é só um contador de inserção. Ao mesclar
dois bancos, os `Z_PK` de um colidem com os do outro e precisam ser
deslocados (offset) antes de inserir.

`Z_PRIMARYKEY` guarda, por entidade Core Data (`WAMessage`,
`WAChatSession`, etc.), o maior `Z_PK` já usado. Depois de inserir linhas
manualmente, é preciso atualizar essa tabela — senão o WhatsApp pode tentar
usar um `Z_PK` que seu script já ocupou, na próxima vez que gravar algo.

## `ZWACHATSESSION.ZCONTACTJID` — a identidade da conversa

O JID (Jabber ID, herdado do XMPP) identifica quem é a outra ponta:

- `<numero>@s.whatsapp.net` — contato individual, identidade "clássica" por
  número de telefone
- `<id>@lid` — identidade nova ("linked ID"), parte da migração gradual do
  WhatsApp pra desacoplar a conta do número de telefone
- `<id>@g.us` — grupo (o mesmo grupo sempre tem o mesmo `@g.us`, mesmo que
  o assunto/nome mude)
- `<numero>@status` — não é uma conversa de verdade, é o "feed" de
  atualizações de status daquele contato

> [!WARNING]
> **`@lid` diferente do `@s.whatsapp.net` NÃO é bug**
> Uma mensagem pode ter `ZFROMJID = "123@lid"` mesmo dentro de uma conversa
> cuja `ZCONTACTJID` é `"5511...@s.whatsapp.net"`. Isso é esperado — faz
> parte de como o WhatsApp vem migrando contatos pra identidade `@lid` aos
> poucos. Ver [Hipótese testada e descartada](bugs-encontrados.md#hipótese-testada-e-descartada--jid-do-remetente-desencontrado).

## `ZWAMESSAGE` — colunas que importam pra mesclagem

| Coluna | O que é |
|---|---|
| `ZCHATSESSION` | FK pra `ZWACHATSESSION` — de qual conversa é essa mensagem |
| `ZMESSAGEDATE` | timestamp Core Data (segundos desde **2001-01-01**, não Unix epoch) |
| `ZSORT` | **contador local por conversa**, reinicia do 1 em cada `ZCHATSESSION` — ver [Bug 2 — ZSORT não é global](bugs-encontrados.md#bug-2--zsort-não-é-global-causa-raiz-principal) |
| `ZISFROMME` | 1 = mensagem enviada por mim, 0 = recebida |
| `ZFROMJID` / `ZTOJID` | remetente/destinatário como string JID (não FK) |
| `ZGROUPMEMBER` | FK pra `ZWAGROUPMEMBER` — só relevante em mensagem de grupo |
| `ZMEDIAITEM` / `ZMESSAGEINFO` / `ZPARENTMESSAGE` | FKs pra outras tabelas |
| `ZTEXT` | conteúdo de texto (nulo pra mídia sem legenda) |

### Conversão de data

```sql
-- Core Data epoch (2001-01-01) -> data legível
SELECT datetime(ZMESSAGEDATE + 978307200, 'unixepoch') FROM ZWAMESSAGE;
```

## `ZWACHATSESSION.ZMESSAGECOUNTER` — não é o que o nome sugere

> [!CAUTION]
> **Achado deste projeto**
> `ZMESSAGECOUNTER` **não é uma contagem de mensagens**. É exatamente
> `MAX(ZWAMESSAGE.ZSORT)` daquela conversa **+ 1** — confirmado comparando
> com dois bancos originais, intocados. É o cursor que o WhatsApp usa pra
> saber que `ZSORT` dar à PRÓXIMA mensagem nova (enviada ou recebida)
> naquela conversa. Se esse campo ficar desatualizado depois de uma edição
> manual do banco, toda mensagem nova colide com uma mensagem já existente.
> Ver [Bug 3 — ZMESSAGECOUNTER é um cursor, não uma contagem](bugs-encontrados.md#bug-3--zmessagecounter-é-um-cursor-não-uma-contagem).

## Chaves estrangeiras (para remapear `Z_PK` corretamente)

| Tabela | Coluna | Aponta para |
|---|---|---|
| `ZWACHATPROPERTIES` | `ZCHATSESSION` | `ZWACHATSESSION` |
| `ZWACHATSESSION` | `ZGROUPINFO` | `ZWAGROUPINFO` |
| `ZWACHATSESSION` | `ZLASTMESSAGE` | `ZWAMESSAGE` |
| `ZWACHATSESSION` | `ZPROPERTIES` | `ZWACHATPROPERTIES` |
| `ZWAGROUPINFO` | `ZCHATSESSION` | `ZWACHATSESSION` |
| `ZWAGROUPINFO` | `ZLASTMESSAGEOWNER` | `ZWAGROUPMEMBER` |
| `ZWAGROUPMEMBER` | `ZCHATSESSION` | `ZWACHATSESSION` |
| `ZWAGROUPMEMBER` | `ZRECENTGROUPCHAT` | `ZWACHATSESSION` |
| `ZWAMEDIAITEM` | `ZMESSAGE` | `ZWAMESSAGE` |
| `ZWAMESSAGE` | `ZCHATSESSION`, `ZLASTSESSION` | `ZWACHATSESSION` |
| `ZWAMESSAGE` | `ZGROUPMEMBER` | `ZWAGROUPMEMBER` |
| `ZWAMESSAGE` | `ZMEDIAITEM` | `ZWAMEDIAITEM` |
| `ZWAMESSAGE` | `ZMESSAGEINFO` | `ZWAMESSAGEINFO` |
| `ZWAMESSAGE` | `ZPARENTMESSAGE` | `ZWAMESSAGE` (auto-referência, ex: resposta a mensagem) |
| `ZWAMESSAGEDATAITEM` | `ZMESSAGE` | `ZWAMESSAGE` |
| `ZWAMESSAGEINFO` | `ZMESSAGE` | `ZWAMESSAGE` |
| `ZWAVCARDMENTION` | `ZMEDIAITEM` | `ZWAMEDIAITEM` |

Isso está implementado como o dict `refs` em [merge_dedup.py](../scripts/merge_dedup.py).

## Ver também

- [algoritmo-de-mesclagem](algoritmo-de-mesclagem.md)
- [bugs-encontrados](bugs-encontrados.md)
- [criptografia-backup-ios](criptografia-backup-ios.md)
