# R09 query-plan experiment

Tested on local PostgreSQL 17 with pgvector using 10,000 synthetic tickets and 20,000 public comments. Organisation A has 8,000 tickets and organisation B has 2,000. The filtered list uses a 20-row page at offset 20.

## Reproduction

1. Start a fresh PostgreSQL 17 instance with pgvector and apply the Alembic migrations from the commit in `source-commit.txt`.
2. Execute `seed.sql`, then run `VACUUM (ANALYZE)` on `tickets` and `comments`.
3. Run `queries.sql` once to warm the queries, then three times for the baseline.
4. Run `index-experiment.sql`. Warm the same queries once and capture three more runs. Use the same fixture and settings for both sets.

## Results

| Query | Baseline median | Indexed median |
|---|---:|---:|
| Filtered staff ticket list | 0.533 ms | 0.186 ms |
| Public ticket conversation | 0.096 ms | 0.068 ms |
| Operations dashboard unresolved counts | 3.707 ms | 1.763 ms |

The first controlled baseline for the ticket list rejected 608 rows by filter. The indexed plan no longer reported rows removed by that filter. The dashboard changed from a sequential scan to an index-only scan and reduced shared buffer hits from 213 to 45 in the first recorded trials. The conversation plan used the same index across both conditions. The experimental index occupied 664 kB. Index maintenance adds write and storage overhead. This run measured reads only.

Migration `361c0597aa1c` adds the index under its application name. The single run in `migrated-index-plans.txt` verifies plan selection after migration. The three warmed trials on each side support the timing comparison.
