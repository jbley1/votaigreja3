# 🏆 VotaIgreja — Sistema de Eleições Evangélico

Sistema web completo de votação para igrejas evangélicas, desenvolvido em Python/Flask.
Responsivo para celular, tablet, computador e televisão.

---

## ✅ Funcionalidades

### 👤 Tipos de Usuário

| Funcionalidade | Administrador | Membro |
|---|:---:|:---:|
| Criar eleições | ✅ | — |
| Adicionar candidatos (foto, nome, descrição) | ✅ | — |
| Gerenciar membros | ✅ | — |
| Gerar links de convite | ✅ | — |
| Configurar banco de dados | ✅ | — |
| Importar dados de planilha | ✅ | — |
| Histórico de eleições | ✅ | — |
| Votar em eleições ativas | — | ✅ |
| Filtrar eleições (data, cargo, local) | — | ✅ |
| Ver ranking de resultados | — | ✅ |
| Histórico de votos pessoal | — | ✅ |
| Perfil (foto, senha, dados) | — | ✅ |

---

## 🚀 Instalação Rápida

### Windows
```
1. Instale Python 3.10+ (python.org)
2. Extraia os arquivos
3. Clique com o botão direito em start.bat → "Executar como Administrador"
   (necessário para liberar o firewall automaticamente)
4. O sistema exibirá o endereço da rede local, exemplo:
      Nesta máquina:  http://localhost:5000
      Rede local:     http://192.168.1.10:5000  ← use este em celulares e outros PCs
```

### Linux / Mac
```bash
chmod +x start.sh
./start.sh
# O sistema exibirá o IP da rede local automaticamente
```

### Credenciais Padrão
```
Usuário:  admin
Senha:    Admin@123
⚠️  Altere a senha imediatamente no primeiro acesso!
```

### ⚠️ Solução: "Não é possível acessar este site / conexão recusada"

Este erro ocorre quando o **Firewall bloqueia a porta 5000**.

**Windows — solução automática:**
> Execute o `start.bat` **como Administrador** (clique direito → Executar como Administrador).
> O script abre a porta 5000 no Firewall automaticamente.

**Windows — solução manual (se necessário):**
```
1. Abra o Menu Iniciar → pesquise "Firewall do Windows com Segurança Avançada"
2. Clique em "Regras de Entrada" → "Nova Regra..."
3. Tipo: Porta → TCP → Porta específica: 5000
4. Ação: Permitir a conexão
5. Aplique para: Domínio, Privado, Público
6. Nome: VotaIgreja-5000 → Concluir
```

**Linux — solução manual (se necessário):**
```bash
# UFW (Ubuntu/Debian)
sudo ufw allow 5000/tcp

# Firewalld (CentOS/Fedora)
sudo firewall-cmd --add-port=5000/tcp --permanent
sudo firewall-cmd --reload
```

**Para descobrir o IP do servidor:**
```
Windows: abra o Prompt de Comando e digite: ipconfig
Linux:   abra o Terminal e digite: ip a
```
Use o endereço IPv4 local (geralmente 192.168.x.x ou 10.x.x.x) nos outros dispositivos.

---

## 🗄️ Banco de Dados

Acesse **Menu → Banco de Dados** para configurar.

### SQLite (padrão — recomendado para início)
- Zero configuração
- Arquivo local `.db`
- Suporta até ~500 usuários simultâneos com WAL

### PostgreSQL (produção com 500+ usuários)
- Requer servidor PostgreSQL instalado
- Preencha: host, porta, banco, usuário, senha
- O sistema cria as tabelas automaticamente

### MySQL / MariaDB
- Preencha: host, porta, banco, usuário, senha
- O sistema cria as tabelas automaticamente

---

## 📊 Importação de Planilha

### Formato para Membros (`usuarios`)
| Coluna | Obrigatório | Descrição |
|---|:---:|---|
| `usuario` | ✅ | Login do membro (sem espaços) |
| `nome` | ✅ | Nome completo |
| `senha` | — | Padrão: `Mudar@123` |
| `email` | — | E-mail opcional |
| `igreja` | — | Nome da congregação |
| `local` | — | Cidade/Estado |

### Formato para Candidatos
| Coluna | Obrigatório | Descrição |
|---|:---:|---|
| `nome` | ✅ | Nome do candidato |
| `descricao` | — | Bio/apresentação |

---

## 📱 Responsividade

O sistema foi desenvolvido para funcionar perfeitamente em:
- 📱 **Celular** (320px+)
- 📟 **Tablet** (768px+)
- 💻 **Computador** (1024px+)
- 📺 **Televisão** (1600px+)

---

## 🔗 Fluxo de Convite

1. Admin acessa **Convites → Gerar Link**
2. Copia o link gerado
3. Envia por WhatsApp, e-mail ou imprime
4. Membro acessa o link e cria sua conta
5. Cada link é válido para **1 uso apenas**

---

## ⚡ Deploy para Produção (500+ usuários)

```bash
# Usar Gunicorn com múltiplos workers
./start.sh prod

# Ou diretamente:
gunicorn -c gunicorn.conf.py wsgi:app
```

Para alta concorrência, recomenda-se:
- PostgreSQL como banco de dados
- Nginx como reverse proxy na frente do Gunicorn
- Mínimo 4 cores de CPU para 500 usuários simultâneos

---

## 🗂️ Estrutura do Projeto

```
sistema_votacao/
├── app.py              ← App factory (ponto de entrada)
├── models.py           ← Modelos SQLAlchemy
├── config.py           ← Configuração de banco de dados
├── utils.py            ← Importação Excel, upload de imagens
├── wsgi.py             ← Entrada Gunicorn
├── gunicorn.conf.py    ← Configuração produção
├── start.bat           ← Inicializar no Windows
├── start.sh            ← Inicializar no Linux/Mac
├── requirements.txt
├── blueprints/
│   ├── auth.py         ← Login, logout, registro
│   ├── admin.py        ← Painel administrativo
│   └── voter.py        ← Área do membro votante
├── templates/
│   ├── base.html       ← Layout principal com sidebar
│   ├── setup.html      ← Configuração de banco de dados
│   ├── auth/           ← Login e registro
│   ├── admin/          ← Templates do admin
│   ├── voter/          ← Templates do votante
│   └── errors/         ← Páginas de erro
├── static/
│   ├── css/main.css    ← Design completo responsivo
│   └── js/main.js      ← Interações e JavaScript
└── uploads/            ← Fotos de candidatos e avatares
```

---

## 🙏 Versículos do Sistema

O sistema exibe versículos bíblicos no dashboard como encorajamento espiritual:
- Lucas 16:10 — Fidelidade
- Efésios 4:32 — Amor fraternal

---

## 📞 Suporte

Para dúvidas técnicas, verifique:
1. Se o Python 3.10+ está instalado
2. Se todas as dependências foram instaladas (`pip install -r requirements.txt`)
3. Se a pasta `uploads/` existe e tem permissão de escrita
4. Os logs em `logs/error.log` (modo produção)
