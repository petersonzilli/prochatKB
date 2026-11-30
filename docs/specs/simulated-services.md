# Spec · Simulated services

Two separate packages play the bank's systems and Receita Federal's site, so that every demonstration and acceptance scenario runs on one machine with realistic boundaries. They are third parties to the platform: `aopkb`, `simbanco` and `cnpjota` never import each other; the only link is a resource address in the catalog. Requirements: INT-09, GOV-06.

## 1. Common rules

- Each runs as its own local HTTP service (`127.0.0.1`), started by its own command; the platform never starts them. When a service is down, the platform's actions fail as they would with any third party.
- Each has its own data folder outside the station (`~/.simbanco`, `~/.cnpjota`).
- Seed data are fictitious and live in `seed/simbanco/` and `seed/cnpjota/`. Real personal data never enter the repository.
- Each exposes `/saude` (service name, PID, port, configuration, data loaded, start time), and the commands `servir [--substituir]`, `no-ar`, `parar`, `situacao`.
- Writes are idempotent by the key the gateway sends; a repeated key returns the first result.

## 2. simbanco

A Starlette service (default port 8791) with one path prefix per system. All data are synthetic.

| System | Path | Operations | Used by |
|---|---|---|---|
| Cadastro | `/cadastro` | List pending onboarding requests by date; read a request; register a business customer (write); read a customer; read-only SQL over views `v_clientes_pj` and `v_solicitacoes`. | Cadastros AOPs, investigation |
| Listas restritivas | `/listas` | Screen a CNPJ and partner names against sanctions and PEP lists; returns matches with list, entry and match score. | Cadastros AOPs |
| Gerentes | `/gerentes` | Find the commercial manager responsible for a customer. | Notes beat |
| Comunicação | `/comunicacao` | Send an internal notification or an internal document to a bank user; refuses external addresses; every message goes to an outbox the demo can show. | Cadastros AOPs, notes beat |
| Operações de crédito | `/operacoes` | Read a credit operation by number; list received working-capital tickets. | Transacional AOPs |
| Clientes e contas | `/contas` | Customer identities (for the chat channel), list a customer's accounts, read a balance with its observation time; the statement: the period of the last N months by the bank's clock, and one month's postings filtered by merchant and instrument. | Pix AOPs, expenses, conversation |
| Pix | `/pix` | Read the limit in force for an account, amount and time; execute a transfer (write, irreversible); schedule a transfer; read a transfer by idempotency key (verification of uncertain results); request a limit change. | Pix AOPs |
| DICT e contatos | `/dict` | List a customer's saved recipients matching a term (a full name or key matches only that contact); resolve a Pix key to a masked name and institution. | Pix AOPs |
| Canal digital | `/canal` | Issue a one-time code of the strong confirmation to the customer's simulated app; verify a code (single use, valid for 5 minutes). | Conversation |
| Conhecimento | `/conhecimento` | Full-text search and read over corporate documents (procedures, internal notices, service scripts). | Knowledge tier B |

### 2.1 Behavior that demonstrations depend on

- **Clock.** simbanco has its own clock, real by default and fixable for demos: `simbanco relogio definir 2026-11-27T22:10-03:00` or `simbanco relogio real`. Pix limits use this clock.
- **Pix limits.** Each account has a daytime limit and a nighttime limit with a nighttime window (fictitious defaults: R$ 1.000,00 between 20:00 and 06:00). A transfer above the limit in force is refused with reason `limite_excedido`, the limit available now and the start of the next period. Splitting a transfer within the same period counts against the same period's limit. A limit change request takes effect after a waiting term (configurable).
- **Strong confirmation.** When a confirmation requires the channel's strong confirmation, the conversation asks simbanco to issue a one-time code to the customer's simulated app (`canal.emitir_codigo`); `simbanco codigo --cliente <id>` shows the last code, and the conversation accepts it as the customer's confirmation after verifying it (`canal.verificar_codigo`). In controlled mode, codes come from the controlled backend and `aopkb controlado codigo --cliente <id>` shows the last one; `aopkb controlado relogio --definir <instante>` fixes the controlled clock.
- **Balances** carry their observation time; a transfer revalidates the balance itself and refuses with `saldo_insuficiente`.
- **Restrictive lists** return a partial match for one fictitious partner name in the seed, to exercise operator review.
- **Uncertain results.** A failure switch (`simbanco falha <sistema> --ligar`) makes a system accept a write and drop the response, to exercise `conferir` and `repetir_com_chave`.
- **SQL.** The read-only endpoint accepts only named queries over the views, with parameters, a row limit and a time limit.
- **Statement (CNV-17).** The period of the last N months counts the current month by the bank's clock, from the first day of the oldest month to today. A month's postings stop at today and are filtered by merchant and by instrument (`todos`, `cartao_credito`, `conta`). Each month takes `extrato_atraso` seconds (10 in the seed, longer than a live router turn), so a demonstration can talk while the query runs. `simbanco falha extrato:2026-08 --ligar` fails one month, to exercise an answer that states what was obtained. In controlled mode, the gateway switch `extrato:<mês>` fails a month and `segurar:<integração>` holds an integration's answers until it is turned off, so tests act while a task is in progress.

### 2.2 Seed

`seed/simbanco/` holds: onboarding requests for several dates (numeric CNPJs, one company whose legal nature has no checklist route, one partner name that matches a restrictive list, and, on a later date, one company with an alphanumeric CNPJ and one request with complementary notes); credit operations and tickets (one for a customer with an alphanumeric CNPJ); customers with two accounts, balances and saved recipients with similar names; corporate documents for the knowledge base; and the restrictive lists.

### 2.3 Planned conversation fixtures [1d]

These synthetic cases extend the existing fixtures when their [demonstration scenarios](../demos/demos.md) are selected. The Phase 1c fixture behavior describes the baseline.

| Case | Planned service behavior |
|---|---|
| **Pix quote and renewed confirmation** (CNV-18) | Provide a quote tied to the operation and the simulated clock. Return typed fee, total debit and expiry. Reject an expired or changed quote before writing and support a controlled case where terms change while the customer is deciding. Verification returns the result of the original attempted write by its idempotency key. |
| **Recurring charge investigation** (CNV-15, CNV-19) | Provide bounded, read-only transaction history for the authenticated customer with identifiable postings and enough provenance to establish what period was inspected. Include synthetic Spotify postings and an authorized document that may support a trial hypothesis for a specified offer. Include a fixture with insufficient history or evidence. A separate service contract would be needed for any action that stops future charges or opens a dispute. |
| **Annual Uber spending** (CNV-16, CNV-17) | Built for CNV-17: the statement in §2.1, with Uber and iFood postings for C-1001 from November 2025 to December 2026 on the credit card and the account. Totals derive from the matching postings. Voice (CNV-16) reuses it. |

Controlled channel scenarios simulate text delivery boundaries or audio playback positions so interruption and resumption can be tested with the same typed service responses. The bank simulator exposes data and effects through its service contracts. Channel adapters supply input and presentation events.

## 3. cnpjota

A local site that serves Receita Federal's open CNPJ data and plays Receita's public site: it requires an account, may show an access check, and is browsed page by page by the station's browser. Default address `http://cnpjota.localhost:8790`.

### 3.1 Data

- **Open-data snapshot (optional).** `cnpjota ingerir <pasta do retrato> [--uf UF ...]` loads a monthly snapshot of Receita's CNPJ open data (Latin-1, `;`-separated zips) into SQLite: establishments, companies, partners, and the code tables. It writes to a temporary database and renames it when complete; it is resumable; out-of-layout lines are counted and skipped; e-mail and telephone are never loaded or shown.
- **Synthetic complement.** `cnpjota complementar seed/cnpjota/complemento.yaml` adds fictitious companies marked as synthetic: the demonstration companies, including companies with **alphanumeric CNPJs** opened after July 2026 with valid check digits computed by Receita's algorithm, and companies with numeric CNPJs. The demonstrations use only complement companies.

### 3.2 Pages

| Page | Address | Shows |
|---|---|---|
| Sign-in | `/entrar` | E-mail, password, `Entrar`; title "Entre na sua conta". |
| Search | `/` and `/pesquisar?termo=` | Search by CNPJ text with or without punctuation, numeric or alphanumeric; lists matching companies. |
| Record | `/<CNPJ sem pontuação>` | Registration (CNPJ, name, legal nature, status, opening date), location, activities, partners and administrators. |
| Registration proof | `/comprovante/<CNPJ>` | A printable proof of registration and status, for capture as evidence. |
| Filters and directory | `/lista-de-empresas`, `/empresas/<municipio>-<uf>` | Count and paginated directory by opening date. |

Rules: the same labels in every page (`CNPJ:`, `Razão Social:`, `Natureza Jurídica:`, `Situação Cadastral:`), so scripts and record reading are stable; only active companies enter the directory; no page shows contacts; the site has its own name and look and imitates no real site.

### 3.3 Account and access check

Every page requires an account (`cnpjota conta criar <e-mail>`; passwords stored as hashes). After `--verificacao-apos N` pages in a session, every page answers `403` with an access check that only a person clears by clicking. `--aviso <prefixo>` shows a notices page in front of those paths (exercises the browser agent layer). The platform never clears an access check; it calls the operator.

### 3.4 Commands

| Command | Does |
|---|---|
| `cnpjota ingerir <pasta> [--uf UF ...]` | Loads an open-data snapshot. |
| `cnpjota complementar <arquivo>` | Adds the synthetic complement. |
| `cnpjota conta criar <e-mail>` / `conta listar` | Accounts. |
| `cnpjota servir [--porta] [--verificacao-apos N] [--aviso <prefixo>] [--substituir]` | Serves the site. |
| `cnpjota no-ar` / `parar` / `situacao` | Service status and control. |
| `cnpjota backup` / `restaurar` | Accounts and snapshot name; the database is rebuilt by ingestion. |

## 4. Tests

- simbanco: each system's contract; idempotent writes; Pix limits by period including split attempts; clock control; restrictive-list match; uncertain-result switch; SQL named queries only.
- cnpjota: ingestion layout, resumption and contact exclusion; complement with alphanumeric check digits; search with and without punctuation; sign-in on every page; access check and release; notices page; `/saude`, `no-ar`, `parar`, `servir --substituir`.
- Isolation: neither package imports `aopkb`, and `aopkb` imports neither.
- **[1d]** Quote validity and absence of a write after refusal, changed quote or expired confirmation. Historical reads with defined scope, complete and partial data, and a slow controlled response. Existing Phase 1c demonstrations continue to use their original fixtures.
