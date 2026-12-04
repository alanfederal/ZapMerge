---
title: Algoritmo de mesclagem de dois ChatStorage.sqlite
tags:
  - metodo
  - algoritmo
status: validado
---

# Algoritmo de mesclagem de dois ChatStorage.sqlite

Como juntar dois bancos do WhatsApp (mesmo número, mesmo tipo de conta —
normal com normal, nunca normal com Business) num só, sem duplicar
conversas e sem quebrar a ordenação interna. Implementado em
[merge_dedup.py](../scripts/merge_dedup.py).

**Pré-requisito:** os dois bancos já extraídos (descriptografados) dos
respectivos backups — ver [criptografia-backup-ios](criptografia-backup-ios.md).

## Visão geral

```mermaid
graph TD
    A[Banco ANTIGO] -->|copiado como base| E[Banco de saída]
    B[Banco RECENTE] -->|ATTACH DATABASE| E
    E --> C{Corte de data:<br/>MAX ZMESSAGEDATE do banco antigo}
    C --> D[Selecionar mensagens do banco<br/>recente APÓS o corte]
    D --> F[Detectar duplicatas de conversa]
    F --> G[Inserir linhas novas,<br/>remapeando Z_PK]
    G --> H[FIX 1: nome/assunto atualizado]
    H --> I[FIX 3: renumerar ZSORT]
    I --> J[FIX 4: recalcular ZMESSAGECOUNTER]
    J --> K[Validar: integridade,<br/>órfãos, colisões]
```

## Passo 1 — o corte de data

O corte é `MAX(ZMESSAGEDATE)` do banco **antigo** inteiro. Tudo no banco
**recente** com data posterior a isso é "novo" e precisa ser importado.

> [!WARNING]
> **Pressuposto do método**
> Isso assume que o banco recente é estritamente posterior ao antigo (o
> mesmo WhatsApp, mesmo número, sem sobreposição de uso real dos dois
> aparelhos ao mesmo tempo). Se os dois aparelhos foram usados em paralelo
> por um tempo, o corte simples por data pode perder ou duplicar mensagens
> desse período — nesse caso o algoritmo precisa de ajuste (comparar por
> `ZSTANZAID`, o ID único de mensagem do protocolo, em vez de só data).

## Passo 2 — detectar duplicatas de conversa

Uma conversa do lado **recente** é a MESMA conversa que uma do lado
**antigo** quando:

1. **JID exato bate** — o caso mais seguro. Cobre grupos (`@g.us` não muda)
   e contatos que já estavam em `@lid` nos dois lados.
2. **JID recente é `@lid`, e o nome exibido bate, de forma única, com uma
   conversa antiga não-`@status`** — cobre o caso mais comum: um contato
   que era `@s.whatsapp.net` no banco antigo migrou pra `@lid` no banco
   recente. Só mescla quando o nome é único (evita juntar duas pessoas
   diferentes que por acaso têm o mesmo nome salvo).

Casos ambíguos (nome bate com mais de uma conversa antiga) **não são
mesclados automaticamente** — ficam como conversas novas, pra revisão
manual depois.

> [!CAUTION]
> **O que NÃO fazer**
> Não mescle grupos por nome — só por JID exato. Um grupo pode ser
> renomeado, então dois grupos DIFERENTES podem coincidentemente ter o
> mesmo nome em momentos diferentes. O JID (`@g.us`) é a única identidade
> confiável de um grupo.

## Passo 3 — inserir as linhas novas

Para cada tabela relevante (mensagens, mídia, membros de grupo, etc.):

1. Calcular um **offset** = maior `Z_PK` já usado naquela tabela no banco
   de saída.
2. Copiar cada linha nova do banco recente, somando o offset ao `Z_PK` e a
   qualquer coluna que seja chave estrangeira (ver
   [Chaves estrangeiras](schema-whatsapp-coredata.md#chaves-estrangeiras-para-remapear-z_pk-corretamente)) — EXCETO quando a
   referência aponta pra uma conversa/membro que já existe (aí usa o
   `Z_PK` do lado antigo, não soma offset).

A ordem de inserção importa: tabelas referenciadas primeiro (grupos e
membros antes de conversas, conversas antes de mensagens).

## Passo 4 — os três ajustes pós-inserção (FIX 1, 3, 4)

Inserir as linhas certas não é suficiente — sem estes três ajustes, o
banco passa em toda validação de SQLite (integridade ok, zero órfão) mas o
WhatsApp real não aceita direito. Detalhe completo em
[bugs-encontrados](bugs-encontrados.md):

1. **FIX 1** — atualizar `ZPARTNERNAME` e mesclar `ZWAGROUPINFO` na
   conversa sobrevivente, senão ela fica com nome/assunto desatualizado.
2. **FIX 3** — renumerar `ZSORT` das mensagens migradas, continuando a
   sequência própria da conversa de destino. **Esta é a causa raiz
   principal** de "a busca acha a mensagem mas abrir a conversa não
   mostra".
3. **FIX 4** — recalcular `ZMESSAGECOUNTER` de TODAS as conversas como
   `MAX(ZSORT)+1`. Sem isso, mensagens NOVAS enviadas/recebidas depois da
   restauração colidem com mensagens antigas.

## Passo 5 — validar

Depois de gerar o banco:

- `PRAGMA integrity_check` → `ok`
- Contagem de órfãos (mensagem sem chat, mídia sem mensagem, etc.) → `0`
  em todas as checagens
- `ZCONTACTJID` duplicado fora de `@status` → `0`
- Colisão de `ZSORT` entre mensagens antigas/recentes na mesma conversa →
  `0`
- Descompasso de `ZMESSAGECOUNTER` → `0`

> [!CAUTION]
> **Validação de banco não é suficiente**
> Isso é uma condição NECESSÁRIA mas não SUFICIENTE. Dois dos quatro bugs
> encontrados neste projeto só apareceram usando o WhatsApp de verdade
> depois de restaurar — nunca nesta validação estática. Sempre teste
> restaurando no aparelho e mandando/recebendo mensagem nova antes de dar
> por definitivo. Ver [bugs-encontrados](bugs-encontrados.md).

## Ver também

- [schema-whatsapp-coredata](schema-whatsapp-coredata.md)
- [bugs-encontrados](bugs-encontrados.md)
- [criptografia-backup-ios](criptografia-backup-ios.md)
