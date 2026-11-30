## Corrections

1. **`kaggle competitions download` does have `--unzip` in 2.2.5.** The report said it had none. Changelog 2.2.5: "add `--unzip` to `kaggle competitions download`". Sources: https://raw.githubusercontent.com/Kaggle/kaggle-cli/main/CHANGELOG.md and https://raw.githubusercontent.com/Kaggle/kaggle-cli/v2.2.5/docs/competitions.md
2. **kagglehub `output_dir` needs ≥ 0.4.3, not ≥ 0.4.1.** kagglehub 1.0.3 also requires Python ≥ 3.11 and fixes a `competition_download` crash, so pin 1.0.3. Sources: https://raw.githubusercontent.com/Kaggle/kagglehub/main/CHANGELOG.md and https://pypi.org/project/kagglehub/
3. **`KAGGLE_USERNAME` / `KAGGLE_KEY` are still documented** in `docs/configuration.md` for legacy keys; only the README auth section dropped them. Source: https://raw.githubusercontent.com/Kaggle/kaggle-cli/v2.2.5/docs/configuration.md
4. **RelBench handle resolved.** Use `relbench.load_dataset("rel-hm")` or `"stanford-star/relbench-v1/rel-hm"`, then `ds.load_task(...)`. The dataset README's `"relbench/v1/rel-hm"` and top-level `relbench.load_task` are stale. Sources: https://raw.githubusercontent.com/stanford-star/relbench/v3.1.0/relbench/hf.py and `.../v3.1.0/relbench/load.py`
5. **RelBench `rel-hm` is not a drop-in copy.** `customer_id` and `article_id` are re-indexed to int64 (0…N-1), so hex sampling and leading-zero handling do not apply. `get_db()` also hides rows after 2020-09-14 by default. Source: parquet footers under https://huggingface.co/datasets/stanford-star/relbench-v1/tree/main/rel-hm/db
6. **H&M end date 2020-09-22 is now confirmed** (max `t_dat` in the same footers). The start date 2018-09-20 comes from a secondary EDA: https://obrunet.github.io/recommendation%20system/hm_personalized_fashion_eda
7. **The proposed H&M taxonomy chain was wrong.** `Section → Index` is not functional (7 of 57 sections span up to 3 indexes), and `product_code → product_type_no` fails for 315 of 47,224 codes. Names are not unique keys either. I computed this from https://huggingface.co/datasets/stanford-star/relbench-v1/resolve/main/rel-hm/db/article.parquet and fixed the graph model and aggregation keys.
8. **`neo4j-admin database import full` works in Community.** The full-import page carries no edition label, while incremental import is labelled Enterprise Edition and block format is Enterprise-only. Sources: https://neo4j.com/docs/operations-manual/current/import/full-import/ , `.../import/incremental-import/` , https://neo4j.com/docs/operations-manual/current/database-internals/store-formats/
9. **Kaggle `totalBytes` depends on the endpoint.** `datasets/list` returns the zip size; `datasets/view` returns the uncompressed total. All zip sizes in the report were re-confirmed by `Content-Range` on the download redirect.
10. **`customer_id` format confirmed as 64 lowercase hex characters.** `sample_submission.csv` is 270,280,083 bytes, which equals 1,371,980 × 197 + 23 (64-char ID, twelve 10-digit article IDs). The evaluation page and the EDA agree.
11. **Preflight shell snippet had a bug.** It ran the H&M downloads even after a 403. It is now conditional and treats any non-2xx/3xx as fallback.
12. **Olist flags resolved by streaming:** product and customer columns confirmed, and the repeat rate is 3.12% (96,096 unique customers, 99,441 orders).
13. **Ta Feng has 10 age-group values plus nulls, not 11.** Its 8 `PIN_CODE` values include `Others` and `Unknown`.
14. **Online Retail II has 5,698 distinct descriptions, not 5,699.** The repeat-rate denominators are now stated.
15. **RelBench `item-sales` target is the sum of `price` (revenue), not units.** The hosted stats now list NMAE as the metric; the paper reports MAE. Source: https://huggingface.co/datasets/stanford-star/relbench-v1/resolve/main/rel-hm/tasks/item-sales/manifest.yaml
16. **Token scope added.** Kaggle's introspection endpoint reports `active: true`, `scope: resources.admin:*` and no `exp` field for the supplied token.
17. **dunnhumby graph estimate adjusted** to about 0.38M nodes and 3.1M relationships; transactions reference 92,339 of the 92,353 products.
18. **Deleted:** the Instacart winner F1 ≈ 0.409 (no primary source).
19. **Added:** H&M per-file sizes, the CLI auth precedence, and the 5% sample evaluation range (3.4k–3.8k).

## Still unconfirmed

- **Late rules acceptance.** Whether the H&M rules can still be accepted now (entry deadline was 2022-05-02) needs the owner's browser session. The HTTP code of a successful competition file download is also unseen (expected 302, as for datasets).
- **Full H&M transaction count 31,788,324.** It appears only in secondary sources; the EDA ratios are consistent with it. The raw file is gated.
- **Token expiry.** Introspection returns no `exp`; whether that means "never expires" is not documented.
- **Minimum CLI version for `KAGGLE_API_TOKEN`.** First changelog mention is 1.8.3.
- **Official Kaggle API docs.** https://www.kaggle.com/docs/api is JS-rendered; the OAuth example values (`expires_in: 10800`, `KGRT_`) were read only via the third-party mirror https://context7.com/websites/kaggle_api/llms.txt.
- **DuckDB 2.0.1.** The subsample query was executed on DuckDB 1.5.1 only.
- **Load time and store size** for Neo4j are estimates.
- **MAP@12 sanity bands** are estimates that mix the Kaggle leaderboard and RelBench protocols.
- **Neo4j memory keys and `LOAD CSV` file-URL defaults** were not checked in this track.
- **Instacart original competition web page status.**
- **dunnhumby taxonomy name uniqueness** across parents was not checked.
- **Amazon Reviews loader** (`trust_remote_code=True`) compatibility with current `datasets` releases.

# Dataset choice for the retail recommender / next-purchase knowledge-graph POC

**Bottom line:** use **H&M Personalized Fashion Recommendations** as primary and **dunnhumby The Complete Journey** as fallback. H&M is the only candidate that meets every criterion, but its download is blocked for the supplied Kaggle account (re-verified 2026-11-27) until the owner accepts the competition rules in the browser.

## 0. Method and caveats

- **Sources:** official docs, PyPI, GitHub raw files at release tags, the Kaggle public API, the Hugging Face API, Docker Hub and arXiv, all read on 2026-11-27.
- **Live checks:** read-only Kaggle API calls with the supplied token (file listings, competition pages, leaderboard, status-code probes, token introspection).
- **In-memory verification:** I streamed dunnhumby, Instacart (orders and lookups), Online Retail II, Ta Feng and Olist tables to recount rows. I also read the RelBench `rel-hm` parquet footers and its article table.
- **Files:** nothing was written to the project. Two temp files in the session scratchpad were created and deleted.
- **Token handling:** the token value is not repeated here. It was pasted in plain text and has full scope (`resources.admin:*`), so keep it in a git-ignored `.env` and rotate it after the POC.
- **Kaggle sizes:** `totalBytes` from `datasets/list` is the zip size; from `datasets/view` it is the uncompressed total.
- **Not downloaded:** H&M raw CSVs (403, see §2). H&M facts come from the Kaggle API, the competition pages and RelBench's public copy.

## 1. How `KGAT_` tokens work with the kaggle CLI and kagglehub

| Item | Finding | Source |
|---|---|---|
| Env var | `KAGGLE_API_TOKEN` ("Copied from the settings UI") | https://raw.githubusercontent.com/Kaggle/kaggle-cli/v2.2.5/docs/README.md |
| Token file | `~/.kaggle/access_token` | same |
| Other auth options | `kaggle auth login` (OAuth, enabled in 2.1.1); legacy `~/.kaggle/kaggle.json` | same; https://raw.githubusercontent.com/Kaggle/kaggle-cli/main/CHANGELOG.md |
| CLI precedence | access token → legacy key → OAuth credentials → anonymous | https://raw.githubusercontent.com/Kaggle/kaggle-cli/v2.2.5/src/kaggle/api/kaggle_api_extended.py |
| Token resolution (`kagglesdk`) | `KAGGLE_API_TOKEN` (a value, or a path to a file holding it) → `~/.kaggle/access_token` → `~/.kaggle/access_token.txt` | https://raw.githubusercontent.com/Kaggle/kagglesdk/main/kagglesdk/kaggle_env.py |
| Raw HTTP | `Authorization: Bearer KGAT_...` (verified live, HTTP 200 on `www.kaggle.com/api/v1/...` and `api.kaggle.com/v1/competitions.CompetitionApiService/...`) | live |
| Latest CLI | `kaggle` 2.2.5 (2026-10-22), Python ≥ 3.11, needs `kagglesdk` ≥ 0.1.38; 2.0.0 was GA (2026-02-11) | https://pypi.org/project/kaggle/ ; CHANGELOG |
| Minimum CLI | First mention is 1.8.3 ("Fix Kaggle access token auth KeyError when KAGGLE_API_TOKEN is unset (#874)"). Introducing version **UNCONFIRMED**. Pin 2.2.5. | CHANGELOG |
| Why 2.2.5 | Requires `certifi >= 2026.10.19` (token-leak fix); adds `--unzip` to `competitions download`; adds next-step hints on 403 | CHANGELOG |
| Latest kagglehub | 1.0.3 (2026-10-21), Python ≥ 3.11 | https://pypi.org/project/kagglehub/ |
| kagglehub minimums | 0.4.0: moved to `kagglesdk`, new auth documented. 0.4.1: new tokens for `login()`. **0.4.3: `output_dir` added.** 1.0.3: fixes `competition_download` `AttributeError`. | https://raw.githubusercontent.com/Kaggle/kagglehub/main/CHANGELOG.md |
| kagglehub signatures | `competition_download(handle, path=None, *, force_download=False, output_dir=None)`; `dataset_download` takes the same keywords | https://raw.githubusercontent.com/Kaggle/kagglehub/main/src/kagglehub/competition.py ; README |
| kagglehub cache | `~/.cache/kagglehub/`, override with `KAGGLEHUB_CACHE` | https://raw.githubusercontent.com/Kaggle/kagglehub/main/README.md |

- **Live result:** the token is valid. Introspection (`POST https://www.kaggle.com/api/v1/oauth2/introspect`) returns `active: true`, `scope: resources.admin:*` and no `exp`.
- **Legacy variables:** `KAGGLE_USERNAME` / `KAGGLE_KEY` are still documented for legacy keys. Do not put a `KGAT_` token in them.

## 2. Automation blocker: competition rules (re-verified live)

- **Listing works, download does not.** `GET /api/v1/competitions/data/list/h-and-m-personalized-fashion-recommendations` returned 200. `GET /api/v1/competitions/data/download/<comp>/<file>` returned **403** for all four CSVs: `"You must accept this competition's rules before you'll be able to download files."` Without a token the same calls return 401.
- **No CLI or API way to accept.** The v2.2.5 competitions docs list `list`, `files`, `download`, `submit`, `submission(s)`, `submission-download`, `leaderboard` and `topics`. `kagglesdk`'s competition service has no accept-rules method (https://raw.githubusercontent.com/Kaggle/kagglesdk/main/kagglesdk/competitions/services/competition_api_service.py).
- **Manual step:** the owner must accept at https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/rules. Whether late acceptance still works is **UNCONFIRMED**.
- **Plain datasets are not gated.** Unauthenticated download probes returned 302 for all eight datasets in §3.2, plus `yasserh/instacart-online-grocery-basket-analysis-dataset` and `derrickmwiti/hm-personalized-fashion-recommendations`. Changelog 1.6.11: `Allow unauthenticated usage of "datasets download", "datasets files".`
- **Original Instacart competition is gone from the API.** `instacart-market-basket-analysis` returned 404 on GetCompetition and on the v1 file list. Only dataset mirrors remain.

## 3. Candidate comparison

### 3.1 Criteria matrix

| Dataset | Gated? | Real timestamps | Product text / hierarchy | Customer attributes | Repeat purchases | Published baselines |
|---|---|---|---|---|---|---|
| H&M | **Yes** (403 until rules accepted) | Yes, daily, 734 days | Best: name, free-text description, multi-level taxonomy, images | age, club status, news frequency, FN, Active, hashed postal code | Yes, about 23 rows per customer | MAP@12 leaderboard and RelBench |
| Instacart (mirrors) | No | **No** (relative only) | product name; aisle and department | None | Very strong | next-basket Recall@10 |
| Online Retail II | No | Yes, minute-level, 2 years | short description; **no hierarchy** | country only | Strong | None found |
| Olist | No | Yes, 2016-09 to 2018-10 | category name only | zip prefix, city, state | **3.1%** | None found |
| dunnhumby Complete Journey | No | Relative day index 1–711 plus time of day | no product names; department → commodity → sub-commodity | 7 demographics for 801 of 2,500 households | Strong | next-basket Recall@10 (indicative) |
| RetailRocket | No | Yes, ms, about 4.5 months | **hashed**; category tree of IDs | None | Weak (22,457 purchases) | None found |
| Amazon Reviews | No (Hugging Face) | Yes, but review time | Rich | None | Reviews are not purchases | not on the pages read |
| Ta Feng | No | Yes, daily, **4 months only** | **None** (IDs and subclass code) | age group, area code | Moderate | next-basket Recall@10 |

### 3.2 Slugs, sizes and licences

| Dataset | Kaggle slug(s) | Download size | Rows | Licence |
|---|---|---|---|---|
| H&M | competition `h-and-m-personalized-fashion-recommendations` | 4 CSVs = 4.00 GB; 105,100 JPGs = 30.56 GB | 1,371,980 customers; 105,542 articles; 31,788,324 transactions (**UNCONFIRMED**, secondary) | "Subject to Competition Rules": non-commercial and academic research, no redistribution |
| Instacart | `psparks/instacart-market-basket-analysis` | 207 MB zip (713 MB unzipped) | 3,421,083 orders; 206,209 users; 49,688 products | Mirror labelled CC0; original terms are non-commercial with no third-party sharing |
| Online Retail II | `mashlyn/online-retail-ii-uci` | 15.2 MB zip (94.9 MB CSV) | 1,067,371 | UCI: CC BY 4.0 (Kaggle label CC0) |
| Olist | `olistbr/brazilian-ecommerce` | 44.7 MB zip (126 MB), 9 CSVs | 99,441 orders | CC BY-NC-SA 4.0 |
| dunnhumby | `frtgnn/dunnhumby-the-complete-journey` | 130 MB zip (847 MB unzipped), 8 CSVs | 2,595,732 line items | Kaggle label "Database: Open Database, Contents: Database Contents"; source page states no licence |
| RetailRocket | `retailrocket/ecommerce-dataset` | 305 MB zip (987 MB) | 2,756,101 events | CC BY-NC-SA 4.0 |
| Amazon Reviews 2023 | Official: Hugging Face `McAuley-Lab/Amazon-Reviews-2023`. Kaggle subset `wajahat1064/amazon-reviews-data-2023` (284 MB zip) | 749.9 GB on Hugging Face | 571.54M reviews | Not stated on the pages read |
| Ta Feng | `chiranjivdas09/ta-feng-grocery-dataset` | 14.2 MB zip (63.6 MB CSV) | 817,741 | Kaggle label CC0; origin not stated |

### 3.3 Per-dataset detail and sources

**H&M**
- **Files (Kaggle API):** `articles.csv` 36,127,865 B; `customers.csv` 207,135,859 B; `sample_submission.csv` 270,280,083 B; `transactions_train.csv` 3,488,002,253 B; `images/` in 86 subfolders.
- **Counts:** 1,371,980 customers and 105,542 articles (RelBench parquet footers). The EDA reports 1,362,281 distinct customers and 104,547 distinct articles in transactions.
- **Date range:** 2018-09-20 (EDA) to 2020-09-22 (RelBench footer); 734 distinct days.
- **Schema** (RelBench copy, https://huggingface.co/datasets/stanford-star/relbench-v1/tree/main/rel-hm):
  - transactions: `t_dat, customer_id, article_id, price, sales_channel_id`
  - article (25 columns): `article_id, product_code, prod_name, product_type_no/name, product_group_name, graphical_appearance_no/name, colour_group_code/name, perceived_colour_value_id/name, perceived_colour_master_id/name, department_no/name, index_code/name, index_group_no/name, section_no/name, garment_group_no/name, detail_desc`
  - customer: `customer_id, FN, Active, club_member_status, fashion_news_frequency, age, postal_code`
- **Taxonomy facts (computed):**
  - Cardinalities: 47,224 product codes, 132 product types, 19 product groups, 299 departments (250 distinct names), 57 sections, 10 indexes, 5 index groups, 21 garment groups, 50 colour groups.
  - Dependencies that hold: `department_no → section_no`, `department_no → index_code`, `department_no → garment_group_no`, `index_code → index_group_no`, `product_type_no → product_group_name`.
  - Dependencies that fail: `section_no → index_code` (7 sections), `product_code → product_type_no` (315 codes), `product_code → department_no` (476 codes).
  - `detail_desc` is null for 416 articles; median length is 132 characters.
- **IDs:** `customer_id` is a 64-char lowercase hex string. `article_id` is 10 digits with a leading zero (for example `0706016001` on the evaluation page).
- **Licence text (competition rules page, via API):** "DATA ACCESS AND USE: Non-Commercial Purposes & Academic Research". §7.B: "You agree not to transmit, duplicate, publish, redistribute or otherwise provide or make available the Competition Data to any party not participating in the Competition."
- **Metric:** MAP@12 over the 7 days after training ends; customers with no purchase that week are excluded.
- **Routes that avoid the click-through:**
  - Kaggle dataset `derrickmwiti/hm-personalized-fashion-recommendations` (4 parquet files, 743 MB zip, licence "Unknown"). It conflicts with rules §7.B. Not recommended.
  - RelBench `rel-hm` on Hugging Face (`gated: false`). The three db tables total 188 MB (276 MB with task tables). It holds 15,453,651 transactions from 2019-09-07 to 2020-09-22. Its licence field reads "Kaggle competition rules: non-commercial and academic research only, no redistribution". IDs are re-indexed integers.

**H&M baselines**

| Source | Baseline | Score |
|---|---|---|
| Kaggle final leaderboard (API) | 1st place | 0.03792 |
| | 2nd / 3rd | 0.03741 / 0.03623 |
| | 10th / 20th | 0.03426 / 0.03315 |
| Public notebook titles (API) | Implicit ALS | 0.014 |
| | Recommend Items Purchased Together | 0.021 |
| | Time Decaying Popularity Benchmark | 0.0216 |
| | Public blends | 0.0235–0.0240 |
| RelBench test MAP@12 (https://ar5iv.labs.arxiv.org/html/2407.20060) | Global Popularity | 0.30% |
| | Past Visit | 0.89% |
| | LightGBM | 0.38% |
| | GraphSAGE | 0.80% |
| | ID-GNN | 2.81% |

- RelBench manifest: `val_timestamp: 2020-09-07`, `test_timestamp: 2020-09-14`, `eval_k: 12`, `timedelta: 7 days`. Labels cover `t_dat > timestamp AND t_dat <= timestamp + 7 days`.
- RelBench has 74,575 validation and 67,144 test customers.
- `item-sales` (next-week sum of `price` per article): test MAE 0.076 for LightGBM and for predicting zero, 0.056 for the relational model.
- `user-churn` test AUROC: 55.21 for LightGBM, 69.88 for the relational model.

**Instacart**
- **Verified by streaming `orders.csv`:** prior 3,214,874 / train 131,209 / test 75,000. Users have 4–100 orders (median 10, mean 16.6). There are 134 aisles and 21 departments.
- **Time fields:** only `order_dow`, `order_hour_of_day` and `days_since_prior_order` (max 30). No calendar date, so calendar forecasting is not possible.
- **Licence:** "You may only use the Dataset as-is and only for non-commercial purposes… You will not provide, transmit or make available the Dataset to any third party" (https://gist.github.com/jeremystan/582eba13d6ee27ed465c43dc78934700). The CC0 label on mirrors is questionable.
- **Baselines:** Recall@10 on a 19,435-user sample is 0.0710 (global top-frequency), 0.3260 (personal top-frequency) and 0.3601 (TIFUKNN) (https://ar5iv.labs.arxiv.org/html/2109.14233).

**Online Retail II**
- **Verified by streaming:** 5,942 customers, 5,305 stock codes, 5,698 descriptions, 53,628 invoices (8,292 cancellations), 43 countries. Dates run 2009-12-01 07:45 to 2011-12-09 12:50.
- **Gaps:** 22.8% of rows have no customer ID.
- **Repeat behaviour:** of the 5,881 customers with a purchase invoice, 72.4% have two or more and 36.7% have five or more (mean 6.3).
- **Licence:** CC BY 4.0 (https://archive.ics.uci.edu/dataset/502/online+retail+ii). It is the only candidate with an unambiguously permissive licence.

**Olist**
- **Verified by streaming:** 99,441 orders from 2016-09-04 to 2018-10-17; 96,096 unique customers, 3.12% with more than one order. That makes it unsuitable for next-purchase prediction.
- **Columns:** products have `product_category_name` plus name/description lengths, photo count, weight and dimensions (32,951 rows). Customers have `customer_unique_id`, zip prefix, city and state.

**dunnhumby The Complete Journey**
- **Verified by streaming:**
  - 2,595,732 line items, 2,500 households, 276,484 baskets, 582 stores, `DAY` 1–711, `WEEK_NO` 1–102.
  - `transaction_data.csv` columns: `household_key, BASKET_ID, DAY, PRODUCT_ID, QUANTITY, SALES_VALUE, STORE_ID, RETAIL_DISC, TRANS_TIME, WEEK_NO, COUPON_DISC, COUPON_MATCH_DISC`.
  - `product.csv` has 92,353 rows (92,339 appear in transactions): 44 departments, 308 commodities, 2,383 sub-commodities, 6,476 manufacturers, a National/Private `BRAND` flag and `CURR_SIZE_OF_PRODUCT`.
  - `hh_demographic.csv` has 801 rows with age, marital status, income, homeowner, household composition, household size and kids.
  - Baskets per household: median 79, mean 110.6.
  - 26.2% of household–product pairs in weeks 1–90 were bought at least twice.
- **Other files:** `campaign_desc`, `campaign_table`, `coupon`, `coupon_redempt`, and `causal_data.csv` (696 MB).
- **No calendar dates.** Forecasting works on the day/week index; any calendar would be synthetic.
- **Text is terse:** for example `CONDIMENTS/SAUCES` / `MISC MEAT SAUCES`.
- **Source page:** for "more advanced classroom settings" and "academic research" (https://www.dunnhumby.com/source-files/).
- **Baselines are indicative only.** The next-basket paper reports Recall@10 of 0.0982 (global), 0.2319 (personal) and 0.2396 (TIFUKNN) on a "Dunnhumby" set with 22,530 users, which is not this release.

**RetailRocket**
- 2,664,312 views, 69,332 add-to-carts, 22,457 transactions; 1,407,580 visitors; 417,053 items (Kaggle description).
- All property values are hashed except `categoryid` and `available`. `category_tree.csv` has 1,669 rows.

**Amazon Reviews 2023**
- 54.51M users, 48.19M items, 33 domains, May 1996 to Sep 2023 (https://amazon-reviews-2023.github.io/).
- Metadata includes title, features, description, categories, price and `bought_together`.
- The Hugging Face README loads it with `trust_remote_code=True`.
- Reviews are not purchases, so it suits neither forecasting nor next-purchase prediction.

**Ta Feng**
- **Verified by streaming:** 32,266 customers, 23,812 products, 2,012 subclasses, 120 dates from 2000-11-01 to 2001-02-28. There are 10 age-group values (22,362 rows null) and 8 `PIN_CODE` values. There are 119,578 customer-day baskets; 63.2% of customers have two or more.
- **Baselines:** Recall@10 is 0.0831 (global), 0.1069 (personal), 0.1251 (TIFUKNN) and 0.1526 (DNNTSP), same paper.

## 4. Decision rationale

- **H&M is the only dataset that meets every criterion:** real dates, free text plus a taxonomy, customer attributes, repeat behaviour, and two independent baseline sources including a forecasting baseline. Its costs are the rules click, the non-commercial licence and the need to subsample.
- **dunnhumby is the best zero-click option.** It needs no token, acceptance or subsampling. It has the richest graph schema and 102 weeks for forecasting. Its weaknesses are the relative day index and terse text.
- **Rejected:**
  - Instacart: no time axis, no customer attributes, terms conflict with the CC0 label.
  - Olist: 3.1% repeat customers.
  - RetailRocket: hashed text, 22k purchases.
  - Amazon: reviews are not purchases.
  - Ta Feng: 4 months, no text.
- **Online Retail II** stays in reserve only if the POC must be commercially clean.

## Recommendations for the POC

### Primary: H&M (official competition files)

**Prerequisite (one manual step, not done as of 2026-11-27):** the account owner accepts the rules at https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/rules. Confirm the POC is non-commercial.

**Download** (Python ≥ 3.11):
```bash
pip install "kaggle==2.2.5" "kagglehub==1.0.3" "duckdb==2.0.1"
export KAGGLE_API_TOKEN="$(grep ^KAGGLE_API_TOKEN .env | cut -d= -f2)"   # never commit .env
C=h-and-m-personalized-fashion-recommendations
code=$(curl -s -o /dev/null -r 0-63 -w '%{http_code}' -H "Authorization: Bearer $KAGGLE_API_TOKEN" \
  "https://www.kaggle.com/api/v1/competitions/data/download/$C/articles.csv")
case "$code" in
  2*|3*) DATASET=hm ;;
  *)     DATASET=dunnhumby; echo "H&M preflight HTTP $code -> fallback" ;;   # 403 rules, 401 token
esac
if [ "$DATASET" = hm ]; then
  for f in articles.csv customers.csv transactions_train.csv; do
    kaggle competitions download "$C" -f "$f" -p data/raw/hm --unzip     # ALWAYS use -f
  done
else
  kaggle datasets download frtgnn/dunnhumby-the-complete-journey -p data/raw/dunnhumby --unzip
fi
```
- **Always pass `-f`.** A bare competition download also pulls 105,100 images (30.6 GB).
- **kagglehub equivalent** (≥ 0.4.3, pin 1.0.3): `kagglehub.competition_download(C, path="articles.csv", output_dir="data/raw/hm")`.
- **RelBench alternative** (`relbench==3.1.0`, https://pypi.org/project/relbench/):
  ```python
  import relbench
  ds = relbench.load_dataset("rel-hm")              # or "stanford-star/relbench-v1/rel-hm"
  db = ds.get_db(upto_test_timestamp=False)         # default True hides rows after 2020-09-14
  task = ds.load_task("user-item-purchase")
  ```
  It is not gated but carries the same licence terms, so accept the rules anyway. IDs are integers, so sample with `customer_id % 10 = 0` and expect no leading zeros or image join.

**Subsample** (DuckDB, deterministic; executed on DuckDB 1.5.1 against a synthetic CSV):
```sql
CREATE TABLE tx AS
SELECT CAST(t_dat AS DATE) AS t_dat, customer_id, article_id, price, sales_channel_id
FROM read_csv('data/raw/hm/transactions_train.csv', types={'article_id':'VARCHAR'})  -- keep leading zeros
WHERE t_dat >= DATE '2019-09-07'            -- RelBench-aligned window
  AND right(customer_id, 2) < '1a';         -- 26/256 = 10.2 % of customers
```
- **Expected size (derived from RelBench totals, not measured):**

  | Sample | PURCHASED rows | Active customers | Evaluation customers per week |
  |---|---|---|---|
  | 10.2% (default) | about 1.57M | about 102k | about 6.8k–7.6k |
  | 5.1% (`< '0d'`) | about 0.78M | about 51k | about 3.4k–3.8k |

- **Keep all 105,542 articles** so the taxonomy and embeddings cover the full catalogue.
- **Compute demand series from the full file, not the sample.** Aggregate weekly units and revenue by `product_type_no` and `department_no` (names collide), and store only the aggregates.
- **Load time:** roughly 1–3 minutes for 1.6M relationships with `LOAD CSV` in 10k-row batches is an estimate, **UNCONFIRMED**.
- **Bulk-load option:** `neo4j-admin database import full --input-type=csv|parquet` works in Community with the default `aligned` format. It targets an empty database, or needs `--overwrite-destination`. Run it in a one-off container before the server starts.

**Temporal split** (matches RelBench, so its baselines apply):

| Split | `t_dat` range | Use |
|---|---|---|
| train | 2019-09-07 to 2020-09-07 | Loaded into Neo4j; the only data agents may read during evaluation |
| validation | 2020-09-08 to 2020-09-14 | Kept as parquet outside the graph; tuning |
| test | 2020-09-15 to 2020-09-21 | Kept outside the graph; final MAP@12 |
| leftover | 2020-09-22 | Unused |

- **Recommendation metric:** MAP@12 over customers with at least one purchase in the week.
- **After scoring:** replay the validation and test weeks into the graph as the demo of agents ingesting new data.
- **Forecasting:** weekly bins ending on Mondays (2020-09-07 is a Monday). Use a rolling-origin backtest over the 8 weeks before 2020-09-07, then score validation and test at one-week horizon.

**Sanity bands for MAP@12 on the sample** (estimates, indicative only):

| Method | Expected MAP@12 |
|---|---|
| Top-12 most popular | 0.003–0.008 |
| Customer's own past purchases | about 0.009 |
| Repurchase plus time-decayed popularity, or co-purchase | about 0.02 |
| Strong learned ranker | 0.025–0.035 |
| Above 0.04 | Suspect leakage (leaderboard maximum is 0.03792) |

**Load snippet** (syntax per https://neo4j.com/docs/cypher-manual/current/subqueries/subqueries-in-transactions/; implicit transactions only, `:auto` in Browser; default batch is 1000 rows):
```cypher
CREATE CONSTRAINT customer_id IF NOT EXISTS FOR (c:Customer) REQUIRE c.customer_id IS UNIQUE;
CREATE CONSTRAINT article_id  IF NOT EXISTS FOR (a:Article)  REQUIRE a.article_id  IS UNIQUE;
LOAD CSV WITH HEADERS FROM 'file:///hm/tx_train.csv' AS row
CALL (row) {
  MATCH (c:Customer {customer_id: row.customer_id})
  MATCH (a:Article  {article_id:  row.article_id})
  CREATE (c)-[:PURCHASED {t_dat: date(row.t_dat), price: toFloat(row.price),
                          channel: toInteger(row.sales_channel_id), split: 'train'}]->(a)
} IN TRANSACTIONS OF 10000 ROWS ON ERROR FAIL;
```
- **Constraints:** uniqueness constraints are available in Community; existence, type and key constraints are Enterprise-only (https://neo4j.com/docs/cypher-manual/current/schema/constraints/).
- **Import mount:** put CSVs under the container's `/import` mount (https://neo4j.com/docs/operations-manual/current/docker/mounting-volumes/).
- **Taxonomy (corrected), keyed on `_no`/`_code` columns:**
  - `(:Article)-[:VARIANT_OF]->(:Product {product_code})`
  - `(:Article)-[:OF_TYPE]->(:ProductType {product_type_no})-[:IN_GROUP]->(:ProductGroup {name})`
  - `(:Article)-[:IN_DEPARTMENT]->(:Department {department_no})`
  - `(:Department)-[:IN_SECTION]->(:Section {section_no})`
  - `(:Department)-[:IN_INDEX]->(:Index {index_code})-[:IN_INDEX_GROUP]->(:IndexGroup {index_group_no})`
  - `(:Department)-[:IN_GARMENT_GROUP]->(:GarmentGroup {garment_group_no})`
  - `(:Article)-[:HAS_COLOUR]->(:Colour {colour_group_code})`
  - Do not chain `Section → Index` or `Product → ProductType`.
- **Embedding text:** `prod_name + product_type_name + colour_group_name + detail_desc` (416 articles have no description).
- **Image tag:** `neo4j:2026.10.2-community` (amd64 and arm64, same digest as `latest` on 2026-11-24, https://hub.docker.com/_/neo4j/tags). Memory config keys were not verified in this track.

### Fallback: dunnhumby The Complete Journey

```bash
kaggle datasets download frtgnn/dunnhumby-the-complete-journey -p data/raw/dunnhumby --unzip
# or: kagglehub.dataset_download("frtgnn/dunnhumby-the-complete-journey", output_dir="data/raw/dunnhumby")
```
- **No subsampling.** Load all 2,500 households, 92,353 products, 276,484 baskets and 2,595,732 line items: about 0.38M nodes and 3.1M relationships.
- **Skip `causal_data.csv`** (696 MB), or aggregate it to product × week promotion flags.
- **Graph model:** `(:Household)-[:PLACED]->(:Basket {day, week, trans_time, store_id})-[:CONTAINS {qty, sales_value, retail_disc, coupon_disc}]->(:Product)-[:IN_SUBCOMMODITY]->(:SubCommodity)-[:IN_COMMODITY]->(:Commodity)-[:IN_DEPARTMENT]->(:Department)`, plus `Manufacturer`, `Campaign`, `Coupon`, and demographics as `Household` properties. Key taxonomy nodes on composite names as a precaution.
- **Synthetic date:** if needed, use `DATE '2001-01-01' + (DAY-1)` and flag it `synthetic=true`. Week `w` covers days `7w−8` to `7w−2`.

**Temporal split** (re-verified counts):

| Split | Weeks | Days | Line items | Baskets | Households |
|---|---|---|---|---|---|
| train | 1–90 | 1–628 | 2,251,517 | 242,276 | 2,499 |
| validation | 91–96 | 629–670 | 173,660 | 17,549 | 2,155 |
| test | 97–102 | 671–711 | 170,555 | 16,659 | 2,134 (2,133 also in train) |

- **Metrics:** Recall@10, NDCG@10 and hit rate@10 for each household's next basket.
- **Sanity check:** personal top-frequency must clearly beat global top-frequency (0.23 against 0.10 in the paper's variant).
- **Forecasting:** weekly units by commodity and department over 102 weeks, holding out the same 6 + 6 weeks.

### Dataset-agnostic loader

Use one canonical staging schema so agents and tools do not change between datasets. Select with `DATASET=hm|dunnhumby`.

| Staging table | Columns |
|---|---|
| `customers` | `id`, attributes |
| `products` | `id`, `text`, taxonomy levels |
| `interactions` | `customer_id`, `product_id`, `ts`, `qty`, `price`, `basket_id`, `split` |
| `weekly_sales` | `level`, `key`, `week`, `units`, `revenue` |

### Open questions for the user

1. Will the Kaggle account owner accept the H&M rules, and does Kaggle still allow it for this closed competition? If not, the POC runs on dunnhumby.
2. Is the POC strictly non-commercial or research? If it must be commercially clean, switch the fallback to Online Retail II (`mashlyn/online-retail-ii-uci`, CC BY 4.0 at UCI). The cost is no taxonomy and country as the only customer attribute.
3. The supplied token has full scope and was shared in plain text. Should it be rotated after the POC?