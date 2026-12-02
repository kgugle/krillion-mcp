# Database choice: SQLite first

| Engine | Strength for this project | Tradeoff |
|---|---|---|
| SQLite | Embedded transactional store, relational constraints, small incremental syncs, concurrent readers with WAL, Python standard library, window functions. | Broad scans across millions of popularity observations may eventually merit a columnar engine. |
| DuckDB | Embedded analytical SQL and columnar scans; a good future option for querying exported historical observations. | In-process read/write mode has one owning process; a separate scheduler plus MCP readers requires more coordination than SQLite. |
| chDB | ClickHouse's in-process OLAP engine; strong bulk analytics and data-format support. | Introduces a separate engine and packaging surface before a demonstrated need. It is not chosen as the transactional source store. |

Decision: one SQLite database. No dual-write pipeline and no analysis cache. SQL joins, aggregates and window functions cover the initial tool. Revisit DuckDB/chDB when measured user queries exceed the budget; an explicit bounded export is preferable to exposing a second engine's unrestricted file/network-capable SQL to the model.

Observed on the development machine, using the prior chat prototype: 20 warm runs of rolling averages across 33 games had a median about 0.04 ms; grouping 28,794 popularity entries by round took about 2 ms. These are small-sample SQLite measurements, not cross-engine benchmarks or promises for year-long datasets. Raw plus normalized data occupied about 2.8 MiB. Frequent popularity sampling can dominate growth; users can run a single daily CLI sync and keep MCP auto-sync off. No destructive retention policy is installed.

References:
- [SQLite appropriate uses](https://www.sqlite.org/whentouse.html)
- [SQLite WAL](https://www.sqlite.org/wal.html)
- [DuckDB concurrency](https://duckdb.org/docs/2.0/connect/concurrency)
- [chDB overview](https://clickhouse.com/docs/chdb)
