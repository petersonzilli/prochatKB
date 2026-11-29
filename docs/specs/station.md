# Spec · Station

The station is one installation on one machine: its folder, its lifecycle, its backups and the services both interfaces share. Module: `station`. Storage layout in [architecture.md](../architecture.md) §6; commands in [cli.md](cli.md). Requirements: AUD-05, AUD-07, AUD-10, USR-01 to USR-04.

## 1. Folder and environment

- The station folder is `AOPKB_HOME` (default `~/.aopkb`).
- Environment variables for automation and tests: `AOPKB_SENHA`, `AOPKB_SENHA_NOVA`, `AOPKB_USUARIO`, `AOPKB_FRASE_SENHA`, `AOPKB_SEGREDO_SENHA`, `AOPKB_NAVEGADOR_SEM_JANELA`, `AOPKB_MODELO` (forces a model resource for a test).
- The station object opens its database connections once and closes them; each cockpit request uses one station.

## 2. Repository seed

The code repository carries the seed that a new station starts from:

```text
seed/
  catalogos/<dominio>/...      catalogs of the demonstration domains and comum/
  rascunhos/*.aop              the demonstration AOPs as drafts
  testes/...                   regression cases of the seed AOPs
  skills/<dominio>/<skill>/    seed skills (including the legacy CNPJ validator, version 1)
  fontes/...                   snapshots of authorized public sources
  respostas/...                approved answers of the seed (may be empty)
  politicas_conversa/...       conversation policies
  controlado/                  controlled-mode fixtures and agency scripts
  simbanco/                    simbanco seed data
  cnpjota/complemento.yaml     synthetic companies for CNPJota
  demo/                        input files used by the demo script (tickets, instruction files)
```

## 3. Lifecycle

| Act | What it does |
|---|---|
| `aopkb iniciar [--primeiro-usuario <u>]` | Creates the folder; initializes `base/` with the seed catalogs, sources, answers, policies and regression cases and makes the first commit; initializes `skills/` with the seed skills and tags their versions; copies the seed drafts to `rascunhos/` and the fixtures to `controlado/`; if there are no users, creates the first one with `engenharia`. It never publishes an AOP. On an existing station, it keeps what exists. |
| `aopkb estacao nova <pasta> [--primeiro-usuario <u>]` | Creates a clean minimal station in a new or empty folder: the seed catalogs, sources, answers, conversation policies and skills, and one user with `engenharia` (default `eng`). No drafts, regression cases or controlled-mode fixtures; nothing published. |
| `aopkb estacao demo <pasta> [--publicar] [--copiar-segredos]` | Creates a clean station ready for the demonstrations in a new or empty folder: everything `iniciar` copies, plus the users of `seed/demo/usuarios.yaml` (the roteiro's `eng`, `ana`, `gil`, `arq`, `pol`, `can`, `ate`, `aud`, one role each), all with the password of `AOPKB_SENHA_NOVA` and no change asked at first sign-in. `--publicar` also publishes every seed AOP in call order as the architect. Never touches the station in use; copies its secrets only on request and with an engineering session. |
| `aopkb estado` | Folder, published AOPs, runs waiting and for whom, open proposals and change requests, conversations with an attendant, last backup and restorations. |
| `aopkb estacao conferir` | Checks what the station needs: trail and evidence, base and skills repositories, catalogs, each model resource's agent (installed, version, signed in), Chrome, the secrets resources cite, and each local live service the resources point to (`simbanco`, `cnpjota`), by its `/saude`. Never contacts external sites. Exit `1` if anything is missing. |

## 4. Backup and restore

`aopkb estacao backup --destino <pasta> [--sem-segredos]` writes `aopkb-backup-<data>-<hora>.tar.gz` outside the station; refused while a command conducts a run.

| Included | Excluded |
|---|---|
| `trilha.sqlite` (via SQLite's backup API): runs, revisions, conversations, evidence index, proposals, registry index, custody. `usuarios.sqlite` without sessions. | The browser profile (cookies are machine-bound); the operator signs in again. |
| `evidencias/`. | Agents' logins. |
| `base/` and `skills/`, with `.git` and unpublished edits. | `cache/`, `conducao/`, `controlado/` (from the seed), `sandbox/`, `sessao.json`, gateway state, loose files. |
| `rascunhos/`. | The simulated services' data (they have their own backups). |
| `segredos.cifrados` (AES-GCM, key by scrypt from a passphrase) unless `--sem-segredos`. | |
| `manifesto.json`: package format, `aopkb` version, trail schema, date, machine, who, commits of base and skills, counts, every file's hash, and the replay result of every run. | |

`aopkb estacao restaurar <arquivo> [--sem-segredos]` restores into an empty or missing `AOPKB_HOME`, after checking in a side folder: package format and schema are current (no backward compatibility); every file matches its hash, with nothing extra or missing; secrets open with the passphrase (a wrong one refuses the whole restore); `git fsck` passes on both repositories; every evidence file exists with its hash; every run that replayed correctly still does; the restoring person signs in with a backup user holding `operador` or `engenharia`. If anything fails, nothing is placed. If all pass, the folder takes the station's place, fixtures come from the seed, and the restore enters custody. A run that waited for the browser window waits again; the operator acts in the window before releasing it.

Automatic backup (phase 3) runs in the cockpit at a configured interval, without secrets, and reports failures on every screen.

## 5. Formats and archived stations

- Code reads only the current format of each artifact (language, blueprint, catalogs, trail, backup). When a format changes, artifacts are regenerated; the trail is never rewritten.
- The trail format is 2 since phase 1d (command sequences, admissions, exact acts). Opening a trail in another format is refused with the formats found and expected.
- A station whose trail is in an earlier format is **archived**: moved to its own folder with an `arquivo.yaml` (`arquivada_em`, `codigo` commit, `tag`).
- Every run records the code version at start. Facing an earlier format, `auditar` and `replay` prepare the code of the recorded commit (`git worktree` and `uv sync --frozen` in `~/.cache/aopkb/codigo/<commit>`) and run the same command with it, saying which commit they used. `--codigo-atual` refuses to read and only points to the commit.

## 6. Shared services for interfaces

- **Time display:** every output shows time in the computer's zone with the zone indicated (`27/11/2026 13:55 (UTC-03:00)`; ISO 8601 with offset in JSON). The trail stores UTC.
- **Typed value parsing:** values typed by people are read by the field's type (texts and formats kept literally; numbers, logicals, records and lists as YAML; `@file` reads a file).
- **Reading:** summaries of runs, calls, conversations, proposals and audit views used by the CLI and the cockpit.
- **Operation log:** `aopkb.log` (rotated) for background tasks; it is not the trail and is not backed up.
