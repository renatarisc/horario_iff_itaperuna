# Como rodar o projeto Horários IFF Itaperuna no VS Code

O README anterior pulava alguns passos, então o projeto não rodava em outros computadores. Os principais problemas eram:

1. **Faltava o passo de criar o ambiente virtual (`venv`).** A pasta `venv` não vai junto com o projeto: cada computador precisa criar a sua. Se você recebeu uma pasta `venv` copiada de outra máquina, ela não funciona aí (aponta para o Python do outro computador).
2. **O `.env.example` tem configurações de produção** (PostgreSQL, HTTPS obrigatório, `DEBUG=False`). Com ele, o site não abre localmente.
3. **Faltavam instruções sobre o VS Code** (escolher o Python certo e como iniciar o servidor).
4. **O Python precisa ser 3.10 ou mais novo** (exigência do Django 5.2).

O projeto foi atualizado com um README corrigido, um arquivo `.env.dev.example` pronto para uso e a configuração do VS Code (pasta `.vscode`). Use a versão nova do projeto e siga os passos abaixo.

---

## Antes de começar

- Instale o **Python 3.10 ou mais novo** em <https://www.python.org/downloads/>. Na instalação, marque **"Add python.exe to PATH"**.
- No VS Code, instale a extensão **Python** (da Microsoft).
- Se a pasta do projeto tiver uma pasta `venv` ou um arquivo `.env` vindos de outro computador, **apague os dois**.

## Passo a passo

1. No VS Code, abra a **pasta do projeto** (*File › Open Folder*), não só um arquivo.
2. Abra o terminal (*Terminal › New Terminal*) e confira o Python:

   ```powershell
   python --version
   ```

3. Rode os comandos abaixo, **um de cada vez**:

   ```powershell
   python -m venv venv
   venv\Scripts\python.exe -m pip install -r requirements.txt
   copy .env.dev.example .env
   venv\Scripts\python.exe manage.py migrate
   venv\Scripts\python.exe manage.py configurar_grupos
   venv\Scripts\python.exe manage.py createsuperuser
   venv\Scripts\python.exe manage.py popular_exemplo
   ```

   - O `createsuperuser` pede um usuário e uma senha (com no mínimo 10 caracteres). Use esses dados para entrar no sistema.
   - O `popular_exemplo` é opcional: ele cria dados fictícios para testar.

4. Se o VS Code perguntar qual interpretador usar, escolha `.\venv\Scripts\python.exe`. Também dá para escolher em *Ctrl+Shift+P › Python: Select Interpreter*.
5. Para iniciar o sistema, use **uma** destas opções:
   - Aba **Run and Debug** (Ctrl+Shift+D) › escolha **Django: runserver** › clique em ▶.
   - Ou, no terminal: `venv\Scripts\python.exe manage.py runserver`
6. Abra **<http://127.0.0.1:8000>** no navegador (com `http`, **não** `https`).

> O botão ▶ do canto superior direito do editor **não** serve para isso: ele só roda o arquivo aberto, sem iniciar o servidor.

### Se você não recebeu a versão nova do projeto

Crie o arquivo `.env` na pasta do projeto (ao lado do `manage.py`) com este conteúdo:

```
SECRET_KEY=dev-chave-apenas-local-nao-usar-em-producao-123456
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
DB_ENGINE=sqlite
```

---

## Problemas comuns

| Mensagem | O que fazer |
|---|---|
| `'python' não é reconhecido...` ou abre a Microsoft Store | O Python não foi instalado ou ficou fora do PATH. Reinstale marcando "Add python.exe to PATH" e feche e abra o VS Code de novo. |
| `venv\Scripts\python.exe não é reconhecido` / `O sistema não pode encontrar o caminho especificado` | Falta criar o venv (`python -m venv venv`) ou o terminal não está na pasta do projeto. |
| `No Python at 'C:\Program Files\Python311\python.exe'` | A pasta `venv` veio de outro computador. Apague-a e rode `python -m venv venv`. |
| `SECRET_KEY not found` | Falta o arquivo `.env`. Rode `copy .env.dev.example .env`. |
| `No module named 'psycopg'` | O `.env` foi copiado do `.env.example` (produção). Apague-o e rode `copy .env.dev.example .env`. |
| `Bad Request (400)`, ou o navegador muda para `https://` e não abre | O `.env` está com `DEBUG=False`. Use o `.env.dev.example`, limpe o cache do navegador e abra `http://127.0.0.1:8000`. |
| `No module named 'django'` ou `No module named 'decouple'` | As dependências não foram instaladas ou o VS Code está usando outro Python. Rode o comando `pip install` e selecione o interpretador do `venv`. |
| `...Activate.ps1 não pode ser carregado... execução de scripts foi desabilitada` | Não é preciso ativar o venv: os comandos acima já chamam `venv\Scripts\python.exe` direto. |

Se aparecer outro erro, copie a mensagem completa do terminal e envie.
