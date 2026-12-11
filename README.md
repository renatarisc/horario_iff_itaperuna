# Horários IFF Itaperuna

Sistema web (Django 5.2 LTS) para montar o horário semestral do campus.

## Rodando em desenvolvimento

**Pré-requisito:** Python **3.10 ou mais novo** instalado (o Django 5.2 não roda em versões anteriores).
Na instalação do Python no Windows, marque **"Add python.exe to PATH"**. Confira com `python --version`.

Abra um terminal **na pasta do projeto** (no VS Code: *Terminal › New Terminal*) e rode, um por vez:

```powershell
python -m venv venv                                  # cria o ambiente virtual (só na 1ª vez)
venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.dev.example .env                           # configuração pronta para desenvolvimento
venv\Scripts\python.exe manage.py migrate
venv\Scripts\python.exe manage.py configurar_grupos
venv\Scripts\python.exe manage.py createsuperuser
venv\Scripts\python.exe manage.py popular_exemplo   # opcional: dados fictícios
venv\Scripts\python.exe manage.py runserver
```

Depois acesse **http://127.0.0.1:8000** (com `http`, não `https`).

> A pasta `venv` **não vai junto** com o projeto: cada computador cria a sua com `python -m venv venv`.
> Se você recebeu o projeto com uma pasta `venv` copiada de outra máquina, apague-a e crie de novo.
>
> Não use o `.env.example` para desenvolver: ele tem valores de produção (PostgreSQL, HTTPS obrigatório,
> `DEBUG=False`) e o site não abre localmente com eles.

Testes: `venv\Scripts\python.exe manage.py test`

### No VS Code

1. Instale a extensão **Python** (Microsoft).
2. Abra a **pasta do projeto** (*File › Open Folder*), não só um arquivo.
3. Faça os passos acima no terminal integrado (pelo menos até o `createsuperuser`).
4. Se o VS Code perguntar o interpretador, escolha `.\venv\Scripts\python.exe`
   (ou *Ctrl+Shift+P › Python: Select Interpreter*).
5. Para rodar: aba **Run and Debug** (Ctrl+Shift+D) › **Django: runserver** › ▶.
   O botão ▶ do canto superior direito do editor **não** serve: ele roda o arquivo aberto sem o `runserver`.

### Problemas comuns

| Mensagem | Causa e solução |
|---|---|
| `'python' não é reconhecido...` / abre a Microsoft Store | Python não instalado ou fora do PATH. Reinstale marcando "Add python.exe to PATH". |
| `O sistema não pode encontrar o caminho especificado` / `venv\Scripts\python.exe não é reconhecido` | Falta criar o venv (`python -m venv venv`) ou o terminal não está na pasta do projeto. |
| `No Python at 'C:\Program Files\Python311\python.exe'` | A pasta `venv` veio de outro computador. Apague-a e rode `python -m venv venv`. |
| `SECRET_KEY not found` | Falta o arquivo `.env`: `copy .env.dev.example .env`. |
| `No module named 'psycopg'` | O `.env` foi copiado do `.env.example` (PostgreSQL). Use o `.env.dev.example`. |
| `Bad Request (400)` ou o navegador troca para `https://` e não abre | `.env` com `DEBUG=False`. Use o `.env.dev.example` e limpe o cache do navegador para `127.0.0.1`. |
| `No module named 'django'` / `decouple` | Dependências não instaladas ou o VS Code está usando outro Python. Rode o `pip install` e selecione o interpretador do `venv`. |
| `...Activate.ps1 não pode ser carregado...execução de scripts foi desabilitada` | Só acontece se tentar ativar o venv. Não é preciso: os comandos acima chamam `venv\Scripts\python.exe` direto. |

## Organização

| App | Responsabilidade |
|---|---|
| `apps/contas` | Usuário próprio, login/logout/troca de senha, grupos (`grupos.py`, comando `configurar_grupos`) |
| `apps/cadastros` | Semestre, áreas, cursos, turmas, disciplinas (grade curricular), laboratórios, professores, atribuições, preferências de turno |
| `apps/horarios` | Tempos de aula, regras de exceção, grades e aulas; **`services/`** com as regras e o gerador |
| `apps/relatorios` | Quadros por turma, curso, todos os cursos, professor e todos os professores |
| `apps/importacao` | Importação de planilhas .xlsx com prévia: um importador por planilha em `importadores/`, leitura tolerante em `leitura.py`, busca de cursos/turmas/disciplinas em `resolucao.py` |
| `apps/core` | Página inicial, mixins, context processor, dados de exemplo |

As views são pacotes (`views/` com um arquivo por assunto), assim como os models de `cadastros` e `horarios`.

### Regras (`apps/horarios/services/restricoes.py`)

**Obrigatórias** (o gerador nunca viola; ajustes manuais só com "forçar", exceto choques):
choque de turma/professor/laboratório (também garantido por restrições únicas no banco), turnos do curso,
almoço das turmas integrais (M5 ou T1, distribuído automaticamente), reunião de quarta 16h10–17h50,
preferências do professor, máximo de 2 turnos/dia por professor, almoço do professor (não dar M5 e T1 no mesmo dia),
regras de exceção da Direção (bloqueios e aulas fixadas).

**Desejáveis** (penalidades, pesos no topo do arquivo): até 2 aulas da disciplina por dia e seguidas (4 h/a → 2+2),
uma disciplina de exatas por dia, tarde até 17h, professor em turnos consecutivos, turmas sem janelas.

**Cadastro**: carga horária (aulas + orientação ≤ limite do perfil RAD) e mínimo de 9 turnos de preferência
são conferidos na validação da grade.

## Importação de planilhas

Menu **Importar planilhas** (somente Direção de Ensino). Ordem: perfis RAD → cursos → laboratórios →
disciplinas → preferências dos docentes → alocação → laboratórios por turma. Cada envio mostra uma
**prévia** (nada é gravado) com o que será criado/atualizado, erros e avisos; só após **Confirmar** os dados são gravados.
Linhas com erro são ignoradas; as demais são gravadas.

- Cabeçalhos são reconhecidos sem diferenciar maiúsculas, acentos e espaços; a aba certa é encontrada sozinha.
- Códigos de turma (`Info1A`, `info 3a`, `INFO3B`) viram PREFIXO + ano/período + letra. O curso do prefixo é
  deduzido quando não há dúvida e gravado em **Curso › prefixo das turmas**; havendo dúvida
  (ex.: `ELETRO` = Eletrotécnica integrado ou concomitante), preencha esse campo no curso certo.
- Docentes são identificados pelo nome; perfis RAD pelo nome ou por um apelido (**Perfil RAD › apelidos**).
- O ano/período de uma disciplina sem essa informação é deduzido pela turma na alocação.
- O laboratório é gravado por turma + disciplina (a mesma disciplina pode usar laboratórios diferentes por turma).

## Funcionalidades (ajustes de 08/12)

- **Cadastros no próprio sistema** (menu *Cadastros*): todos os modelos do admin, com busca, filtros e permissões por grupo.
  Usuários: a Direção consulta; incluir/editar fica com o superusuário.
- **Matriz curricular** por curso e ano: forma de oferta, regime, séries, minutos da hora/aula (padrão 50), componentes por
  núcleo (Básico/Politécnico/Tecnológico) e totais (subtotais por núcleo, total obrigatório, parte profissionalizante,
  estágio e atividades complementares). Componentes = disciplinas do curso com o mesmo ano de matriz.
- **Atividades de ensino** por docente (NDE e orientações, com nomes dos alunos), somando no máximo 4 h/a na carga.
- **Alocação automática de docentes** nas disciplinas sem docente (mesma área, equilibrando a carga, respeitando o perfil RAD).
- **Laboratórios**: área prioritária, atividades extras (bloqueiam o laboratório na geração) e relatório de ocupação.
- **Geração**: premissas com caixas de seleção (gravadas na grade) e regras excepcionais por docente.
- **Grades**: download .xlsx de qualquer versão; filtro de avisos por tipo.
- **Painel de docentes** no relatório de todos os docentes; **Ajuda** (botão no topo) explicando as telas.

## Segurança

Login obrigatório em todas as páginas (`LoginRequiredMiddleware`), bloqueio por força bruta (django-axes),
logout só por POST, senhas com mínimo de 10 caracteres, sessão de 8h, cabeçalhos de segurança,
HTTPS/HSTS/cookies seguros quando `DEBUG=False`, `SECRET_KEY` e banco por variáveis de ambiente, URL do admin configurável.
Rascunhos de horário só aparecem para quem pode gerar horários.
