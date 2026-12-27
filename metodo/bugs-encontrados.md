---
title: Os 4 bugs encontrados na mesclagem de WhatsApp
tags:
  - metodo
  - bugs
  - achado-central
status: validado
---

# Os 4 bugs encontrados na mesclagem de WhatsApp

O achado técnico central deste projeto. Cada linha aqui custou uma
restauração real num iPhone pra ser descoberta — validação de SQLite
(integridade, contagem, ausência de órfão) **não pegou nenhum dos três
primeiros**. O quarto apareceu depois, num teste com bancos fictícios.

> [!IMPORTANT]
> **Lição principal**
> `PRAGMA integrity_check` dizer "ok" não significa que o WhatsApp vai
> aceitar o banco corretamente. O WhatsApp usa várias convenções internas
> (campos que parecem uma coisa mas são outra, contadores locais por
> conversa) que nenhuma ferramenta de SQLite genérica vai flagar. Só o uso
> real do app — inclusive **mandar e receber mensagem nova** depois de
> restaurar — expõe esses problemas.

## Bug 1 — identidade desatualizada após mesclar

**Sintoma:** um grupo renomeado entre os dois backups fica com o nome
antigo depois de mesclado, mesmo contendo mensagens até a data mais
recente.

**Causa:** ao mesclar uma conversa recente numa antiga já existente, o
código só atualizava `ZLASTMESSAGE`/`ZLASTMESSAGEDATE`/`ZLASTMESSAGETEXT`/
`ZMESSAGECOUNTER` — nunca `ZPARTNERNAME` (nome exibido), e descartava
inteiramente a linha `ZWAGROUPINFO` do lado recente (que carrega o
assunto/nome atual do grupo) em vez de mesclá-la.

**Correção:** ao mesclar, também compara e atualiza `ZPARTNERNAME`
(preferindo o nome mais recente, exceto quando ele é só um número de
telefone puro e o antigo já é um nome resolvido — nesse caso o antigo é
mais informativo), e mescla os campos de `ZWAGROUPINFO` quando o
`ZSUBJECTTIMESTAMP` do lado recente é de fato mais novo.

**Severidade:** cosmética — a conversa continua acessível, só o
nome/assunto fica errado.

---

## Bug 2 — ZSORT não é global (causa raiz principal)

**Sintoma:** uma conversa mesclada mostra o histórico só até o corte
antigo ao abrir; a busca encontra mensagens mais recentes, mas tocar nelas
não leva a lugar nenhum / não abre a partir da conversa.

**Causa:** `ZWAMESSAGE.ZSORT` é um contador **local, por conversa** — cada
`ZCHATSESSION` tem sua própria sequência começando do 1, independente de
`ZMESSAGEDATE` e de `Z_PK`. É esse campo, não a data, que o WhatsApp usa
pra montar a ordem/paginação da tela de conversa. Copiar o `ZSORT` do
banco recente sem ajustar faz as mensagens novas entrarem com um número
BEM MENOR que as milhares de mensagens antigas já na conversa — ficam
"enterradas" no início dela, inacessíveis por scroll normal, mesmo sendo
indexadas pela busca (que aparentemente ordena por texto/data, não por
`ZSORT`).

**Medição:** 103 de 104 conversas mescladas neste projeto tinham essa
colisão.

**Correção:** ao mesclar mensagens numa conversa já existente, renumerar o
`ZSORT` delas pra continuar a sequência da conversa de destino
(`MAX(ZSORT do destino) + 1, +2, ...`), preservando a ordem relativa
original entre elas.

**Severidade:** grave — histórico parece "sumido", apesar de estar
presente no banco.

---

## Bug 3 — ZMESSAGECOUNTER é um cursor, não uma contagem

**Sintoma:** depois de corrigir o Bug 2 e restaurar de novo, mensagens
NOVAS — enviadas ou recebidas AO VIVO, depois da restauração — aparecem
posicionadas no meio do histórico antigo, bem na fronteira entre o corte
antigo/recente, colidindo com mensagens já existentes ali.

**Causa:** `ZWACHATSESSION.ZMESSAGECOUNTER` **não é uma contagem de
mensagens** — confirmado comparando com os dois bancos originais
intocados, ele é exatamente `MAX(ZWAMESSAGE.ZSORT) + 1` daquela conversa.
É o cursor local que o WhatsApp lê pra saber que `ZSORT` dar à PRÓXIMA
mensagem que ele mesmo for gravar (enviada ou recebida) naquela conversa.
A correção do Bug 2 (`MAX(contador_antigo, contador_recente)`) sempre
mantinha o valor **antigo** (que é bem maior que o recente, por ter mais
histórico) — então mesmo com o `ZSORT` das mensagens já certo, o cursor
ficava parado exatamente no limite antigo/recente.

**Como foi descoberto:** só apareceu com uso real do WhatsApp depois de
restaurar (mandando/recebendo mensagem de verdade) — nenhuma validação
estática do banco (integridade, contagem, órfão) detecta isso, porque o
banco em si está estruturalmente correto; o problema é que um campo com
nome enganoso guarda um valor com semântica diferente do que o nome
sugere.

**Medição:** 126 conversas com o cursor desatualizado (praticamente todas
as mescladas, mais algumas por folga natural de `ZSORT`).

**Correção:** recalcular `ZMESSAGECOUNTER` de TODAS as conversas do banco
final, sem exceção, como `MAX(ZSORT) + 1`.

**Severidade:** grave — mensagens novas ficam com posição/data
inconsistente na conversa, mesmo a conversa já estando "corrigida" pelo
Bug 2.

---

## Bug 4 — duas conversas recentes unidas na mesma conversa antiga

**Sintoma:** o mesmo contato aparece no banco recente com duas conversas,
uma pelo número (`@s.whatsapp.net`) e outra pelo `@lid`. As duas são unidas
à mesma conversa antiga, mas cada uma era renumerada do mesmo ponto: as
mensagens novas ficavam com `ZSORT` repetido, e a conversa podia mostrar
como última mensagem uma que não era a mais recente.

**Como foi descoberto:** em 27/12/2026, por `scripts/test_merge_dedup.py`,
com bancos fictícios. Não se sabe se ocorreu no caso real.

**Correção:** renumerar por conversa de destino, juntando as origens em
ordem de data, e tratar por último a conversa recente mais nova. A checagem
`ZSORT repeated among new messages` deve dar 0.

---

## Em aberto — o contato volta a ter duas conversas

Meses depois da restauração do caso testado, o uso diário mostrou duas
conversas por pessoa: a antiga e a atual. A causa não está confirmada. Há
duas hipóteses:

1. A conversa unida fica com o JID antigo, pelo número. Se o WhatsApp passa
   a endereçar o contato pelo `@lid`, pode abrir outra conversa.
2. A conversa `@lid` cujo nome não bate com o da antiga entra separada. O
   script agora avisa (`REVISAR`), mas não une sozinho.

Para decidir, é preciso comparar os `ZCONTACTJID` e as datas das duas
conversas num backup feito depois do problema. Trocar o JID da conversa
unida sem testar num aparelho não é recomendado.

---

## Hipótese testada e descartada — JID do remetente desencontrado

**Hipótese:** mensagens migradas ficam com `ZFROMJID`/`ZTOJID` apontando
pro JID `@lid` recente, diferente do `ZCONTACTJID` da conversa
sobrevivente (que é `@s.whatsapp.net`) — isso quebraria a exibição.

**Por que foi descartada:** comparando com o banco original do iPhone
antigo, **intocado**, o mesmo padrão (`ZFROMJID` com `@lid` diferente do
`ZCONTACTJID` da própria conversa) já existia naturalmente em mensagens de
2025, muito antes de qualquer mesclagem. É comportamento normal do
WhatsApp — parte de como ele vem migrando contatos pra identidade `@lid`
aos poucos, mesmo dentro de uma conversa "antiga". Não é um bug introduzido
pela mesclagem, e não precisa de correção.

**Lição:** antes de "corrigir" algo, comparar com um dado original e
intocado que já funciona — evita gastar esforço numa correção
desnecessária (ou pior, numa correção que introduz um problema novo).

---

## Metodologia de investigação que funcionou

Para os bugs 2 e 3, o padrão que funcionou foi sempre:

1. **Comparar SQL, linha a linha**, o banco antes e depois de uma etapa
   suspeita (`ATTACH DATABASE` os dois e comparar).
2. **Confirmar contra um dado original intocado** antes de assumir que algo
   é bug — o Bug 3 só foi confirmado como cursor (não contagem) comparando
   a mesma fórmula nos dois bancos-fonte, nunca alterados.
3. **Medir a extensão** (quantas conversas afetadas), não só confirmar que
   existe — isso separa "caso isolado" de "problema sistêmico" e evita
   correções incompletas.
4. **Testar no aparelho de verdade**, incluindo o cenário de uso ao vivo
   (mandar/receber mensagem nova), não só reabrir e validar o banco
   estaticamente.

Ver [algoritmo-de-mesclagem](algoritmo-de-mesclagem.md) para onde cada correção entra no fluxo, e
[schema-whatsapp-coredata](schema-whatsapp-coredata.md) para o schema completo das tabelas
envolvidas.
