# Failure Forensics — « où est-ce que ça a cassé ? »

> **Projet 3 du guide BASWE.** Une couche d'observabilité pour pipelines IA
> multi-étapes : chaque exécution produit une trace complète, et quand la sortie
> finale est mauvaise, l'analyseur remonte les spans pour identifier **l'étape
> cause racine** — puis chaque échec confirmé enrichit un dataset d'éval qui
> grandit tout seul. Un mini LangSmith/Braintrust.

## Architecture

```
document ─> intake ─> extraction ─> classification ─> summarization
              │           │              │                 │
              └────────── spans (input, output, prompt, confiance, latence) ──> Trace
                                            │
   flag humain ─> analyse arrière (juge chaque étape) ─> Diagnosis (cause racine
                                            │             + catégorie + preuves)
                                            └─> EvalCase ─> dataset d'éval croissant
                                                              └─> regression_check
```

- **Tracing** (`tracing.py`) : décorateur `@traced_step("nom")` — instrumenter une
  nouvelle étape = 1 ligne. Chaque span capture input/output sérialisés, prompt,
  réponse brute, **score d'auto-confiance 1-5**, latence, erreur éventuelle.
- **Pipeline 4 étapes** (`pipeline.py`) : IO typés Pydantic à chaque étape, avec
  des **modes d'échec injectés et reproductibles** (entité hallucinée « John
  Smith » déclenchée par "annexe jointe", ambiguïté facture/rapport) — il faut des
  échecs pour avoir quelque chose à tracer.
- **Analyse arrière** (`analyzer.py`) : juge déterministe par étape (groundedness :
  les entités extraites existent-elles dans la source ? le type choisi est-il
  supporté par le vocabulaire ?). La **première étape avec une chute de qualité**
  est la cause racine. Taxonomie : hallucination d'extraction, misclassification,
  erreur de propagation, échec de prompt, perte de contexte.
- **Chaîne de preuves** : le diagnostic explique en français : « L'étape
  extraction est la cause racine : entité hallucinée "John Smith" absente du
  document source. L'erreur s'est propagée aux étapes : summarization. »
- **Boucle feedback→eval** (`feedback.py`) : flag confirmé → `EvalCase` ajouté au
  dataset ; `regression_check` re-exécute tous les cas connus contre le pipeline
  courant et calcule le % de « known issues resolved ».

## Démarrage

```bash
uv sync --extra dev --link-mode=copy
uv run --no-sync pytest -v          # 8 tests offline

$env:FORENSICS_AUTOSTART="1"; uv run --no-sync uvicorn forensics.api:app --port 8300
```

```bash
# Traiter un document qui déclenche une hallucination
curl -X POST localhost:8300/v1/process -H "Content-Type: application/json" \
  -d '{"doc_id":"d1","text":"Contrat signé le 3 mars 2026 avec Mme Claire Durand. Voir annexe jointe."}'
curl localhost:8300/v1/traces/<trace_id>/diagnosis    # → cause racine: extraction
curl -X POST localhost:8300/v1/traces/<trace_id>/flag -d '{"confirm":true}' -H "Content-Type: application/json"
curl localhost:8300/v1/analytics                      # étapes/catégories qui échouent le plus
curl localhost:8300/v1/regression-check               # % d'issues connues résolues
```

## Pourquoi c'est différent d'un log

Un log dit *que* ça a échoué. La trace + l'analyse arrière disent **quelle étape**
a produit la première sortie invalide, **pourquoi** (preuves input/output), et
**ce que ça a contaminé en aval** — le temps de diagnostic passe d'heures de
debug manuel à une requête API.
