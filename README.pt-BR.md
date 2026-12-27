# ZapMerge

[English](README.md) · **Português**

Mescle o histórico do WhatsApp de dois iPhones num só — sem perder
mensagens, sem duplicar conversas, e sem quebrar a ordenação interna do
app.

## O problema

Trocou de iPhone e o WhatsApp ficou dividido em dois aparelhos? Um com o
histórico antigo, outro com o recente (às vezes até passando por
WhatsApp Business no meio do caminho)? Não existe função oficial da Apple
ou do WhatsApp pra juntar os dois — a única forma é editar diretamente o
banco de dados que vive dentro do backup criptografado do iOS.

Este repositório documenta um método restaurado com sucesso num caso real e
disponibiliza os scripts. Um problema segue em aberto: veja
[Limitação conhecida](#limitação-conhecida).

> [!IMPORTANT]
> Isto é engenharia reversa de um formato não documentado. Não é afiliado
> à Apple nem ao WhatsApp/Meta. Funcionou no caso testado (iOS 26.x,
> WhatsApp normal — não Business — nos dois aparelhos), mas o schema
> interno do WhatsApp muda entre versões. **Sempre faça backup e teste
> antes de confiar no resultado.** Use por sua conta e risco.

## Como funciona, resumido

1. Abre os dois backups criptografados do iOS (senha do backup + o
   "keybag" do `Manifest.plist`) e extrai o `ChatStorage.sqlite` (o banco
   SQLite onde o WhatsApp guarda tudo) de cada um.
2. Mescla os dois bancos num só: usa o mais antigo como base, importa do
   mais recente só o que é posterior ao corte de data, detecta e une
   conversas duplicadas (contatos que migraram pra identidade `@lid` do
   WhatsApp aparecem com JID diferente nos dois backups).
3. Corrige três problemas que só aparecem *depois* de restaurar de
   verdade — ver [`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md).
4. Regrava o `ChatStorage.sqlite` mesclado dentro de uma cópia do backup e
   recriptografa o `Manifest.db`.
5. Restaura essa cópia no aparelho de destino (via Apple Devices, Finder,
   ou iTunes) como um backup local normal.

Documentação completa, com o porquê de cada etapa:

| Doc | Conteúdo |
|---|---|
| [`metodo/criptografia-backup-ios.md`](metodo/criptografia-backup-ios.md) | Como abrir e regravar um backup criptografado do iOS |
| [`metodo/schema-whatsapp-coredata.md`](metodo/schema-whatsapp-coredata.md) | O schema das tabelas do WhatsApp relevantes pra mesclagem |
| [`metodo/algoritmo-de-mesclagem.md`](metodo/algoritmo-de-mesclagem.md) | O algoritmo passo a passo, com diagrama |
| [`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md) | **Leitura recomendada** — os 3 bugs que só aparecem restaurando de verdade, e como cada um foi descoberto |

## O achado mais interessante

`ZWAMESSAGE.ZSORT` (o campo que o WhatsApp usa pra ordenar as mensagens
numa conversa) reinicia do 1 em **cada conversa separadamente** — não tem
nada a ver com data nem com a chave primária da linha. E
`ZWACHATSESSION.ZMESSAGECOUNTER`, apesar do nome, não é uma contagem de
mensagens: é exatamente `MAX(ZSORT) + 1` daquela conversa — o cursor que o
WhatsApp usa pra decidir a posição da PRÓXIMA mensagem nova.

Nenhum desses dois fatos é documentado em lugar nenhum. Os dois só foram
descobertos comparando bancos originais intocados e, no caso do segundo,
só apareceu testando o envio de uma mensagem nova de verdade depois de
restaurar — nenhuma validação estática de SQLite (integridade, contagem,
ausência de órfão) detecta isso. Detalhe completo em
[`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md).

## Uso

Requisitos: Python 3.10+, biblioteca `cryptography` (`pip install
cryptography`). Sem dependência de ferramenta da Apple.

```bash
git clone https://github.com/Alanfederal/ZapMerge.git
cd ZapMerge

# 1. Extraia os dois ChatStorage.sqlite dos backups (ver metodo/criptografia-backup-ios.md)
# 2. Edite a seção CONFIG no topo de cada script com seus caminhos
#    A senha do backup é pedida na hora (ou lida de ZAPMERGE_BACKUP_PASSWORD);
#    nunca a escreva no script.
python scripts/merge_dedup.py       # gera o ChatStorage.sqlite mesclado
python scripts/assemble_backup.py   # substitui numa CÓPIA do backup + recriptografa
python scripts/validate_backup.py   # valida a partir do disco, antes de restaurar
```

> [!WARNING]
> Nunca rode `assemble_backup.py` direto no backup original. Sempre copie
> a pasta inteira pra um lugar novo primeiro.

## Estrutura

```
ZapMerge/
├── README.md        ← em inglês
├── README.pt-BR.md  ← este arquivo
├── metodo/     ← a documentação técnica (leia isto primeiro)
└── scripts/    ← os scripts Python, parametrizados
```

## Limitação conhecida

Meses depois da restauração, o aparelho do caso testado mostra duas
conversas para a mesma pessoa: a antiga e a atual. A causa não está
confirmada; a suspeita principal é a passagem do WhatsApp do número de
telefone para a identidade `@lid`. O `merge_dedup.py` agora imprime uma
linha `REVISAR` para cada conversa unida só pelo nome ou que ficou sem par.
Detalhes em [`metodo/bugs-encontrados.md`](metodo/bugs-encontrados.md).

## Status e como contribuir

O método foi restaurado num caso real, com a limitação acima. O que falta,
e onde ajuda é bem-vinda:

- Testar com outras versões de iOS/WhatsApp e reportar diferenças de
  schema.
- Cobrir o caso WhatsApp Business ↔ normal de forma mais robusta.
- Melhorar a detecção de duplicata pra casos ambíguos (hoje eles ficam
  como conversas separadas, sem tentativa automática).
- Uma interface (CLI mais amigável, ou um app) por cima dos scripts atuais.
- Uma versão para Android. Hoje o método é só de iPhone para iPhone: o
  Android guarda o WhatsApp em outro banco (`msgstore.db`), com outro
  formato de backup.

Abra uma issue ou PR. Este projeto nasceu de uma necessidade pessoal, mas
o problema claramente não é só meu — se ele te ajudou, um comentário ou
crédito é sempre bem-vindo.

## Autor

[Alanfederal](https://github.com/Alanfederal)

## Licença

MIT — ver [`LICENSE`](LICENSE).
