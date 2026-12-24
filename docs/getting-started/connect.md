# 2. Connect your warehouse

Step 2 of 5 — setup step 1, **Your warehouse**. At the end of it, the portal has your
warehouse's settings stored under a key. Nothing has contacted the warehouse yet.
{ .ax-step }

The form says: *"Its settings are kept in praxis.db, owner-readable only; passwords and keys are
written once into the file you run the deployment with and never kept. Nothing is contacted yet."*


<div class="ui">
--8<-- "docs/.snippets/ui-setup.html"
<div class="ui-main narrow">
<div class="ui-h2">Your warehouse</div>
<div class="ui-chips"><span class="ui-chip on">PostgreSQL</span><span class="ui-chip">MySQL</span><span class="ui-chip">SQL Server</span><span class="ui-chip">Snowflake</span><span class="ui-chip">BigQuery</span><span class="ui-chip">Databricks</span><span class="ui-chip">…</span></div>
<div class="ui-grid2">
<label class="ui-field"><span>Host <b>*</b></span><span class="ui-input">host.docker.internal</span></label>
<label class="ui-field"><span>Port</span><span class="ui-input">5432</span></label>
<label class="ui-field"><span>Database <b>*</b></span><span class="ui-input focus">retail</span></label>
<label class="ui-field"><span>User <b>*</b></span><span class="ui-input">praxis</span></label>
<label class="ui-field"><span>Password</span><span class="ui-input">••••••••••</span></label>
<label class="ui-field"><span>Label · optional</span><span class="ui-input">Retail</span></label>
<label class="ui-field"><span>Key</span><span class="ui-input">retail</span></label>
<label class="ui-field"><span>Description · optional</span><span class="ui-input">Store sales and stock, daily</span></label>
</div>
<p class="ui-faint">▸ More settings</p>
<p class="ui-faint">Stored in praxis.db, which is owner-readable only, and written into the file you run the deployment with. Nothing is contacted yet.</p>
<span class="ui-btn primary">Store the warehouse</span>
</div>
</div>
<p class="ui-caption">A Postgres database on this machine, as Docker reaches it: <code>host.docker.internal</code>, not <code>localhost</code>.</p>

## Name it

- **Label** — what the warehouse is called on every page. Change it whenever you like.
- **Key** — short and permanent: a lowercase letter, then up to nine letters or digits. It is
  suggested from the label. The warehouse's model lives in `cubes/<key>/` and `views/<key>/`,
  and every cube and view in it is named `<key>_…` — `retail_fact_daily_sales` — so it cannot
  change once stored. `default` is reserved.

The first run adds the first warehouse; more are added from **Setup → Warehouses**, up to eight.

## Pick the type

| Databases | Warehouses and lakehouses |
|---|---|
| **PostgreSQL** — Postgres, or anything speaking its protocol | **Snowflake** — an account, a warehouse and a database |
| **MySQL** — MySQL or MariaDB | **BigQuery** — a Google Cloud project and a service account |
| **SQL Server** | **Databricks** — a SQL warehouse's JDBC URL and a token |
| **ClickHouse** — over HTTP | **Redshift** |
| **DuckDB** — a file, or MotherDuck | **Athena** — query S3 |
| | **Trino** — Trino or Presto |

## Fields

Required fields are marked; optional ones say **optional**. Less common settings are under
**More settings**. Every type also has an optional **Description**, shown on the Warehouses page and not
read by the agent.

=== "Postgres / MySQL / SQL Server / Redshift"

    - **Host** — starts as `host.docker.internal`. A database on this machine is
      `host.docker.internal` from inside a container, never `localhost`.
    - **Port** — 5432 / 3306 / 1433 / 5439
    - **Database**, **User**, **Password**
    - More settings: **Encrypt the connection**, **Server certificate** (paste a PEM), and for SQL
      Server **Windows domain**

=== "Snowflake"

    - **Account identifier** — like `xy12345.eu-central-1`, without `.snowflakecomputing.com`
    - **Warehouse** — the compute that runs the queries, not the database
    - **Database**, **User**, **Password**
    - More settings: **Role**, **Sign in with** (password, key pair, OAuth, password and MFA)

=== "BigQuery"

    - **Project** — the project ID, not its display name
    - **Service account key** — paste the whole JSON. If the key belongs to a different project,
      the form offers **Use X**
    - More settings: **Dataset location** (e.g. `EU`)

=== "Databricks"

    - **JDBC URL** — starts with `jdbc:`
    - **Access token**
    - **Accept the Databricks driver licence** — the driver will not load without it
    - **Database**; more settings: **Catalog**

=== "Athena"

    - **Access key ID**, **Secret access key**, **Region**
    - **Where results are written** — an `s3://` location
    - More settings: **Workgroup**

=== "ClickHouse / Trino / DuckDB"

    - ClickHouse: **Host**, Port 8123, Database, User, Password
    - Trino: **Host**, Port 8080, **User**, Password, **Catalog**, Schema
    - DuckDB: **Database file** (empty means in-memory); more settings: **MotherDuck token**

**Other settings** takes any extra `CUBEJS_DB_*` / `CUBEJS_AWS_*` setting by name, for a
warehouse option the form does not list.

Click **Store the warehouse**. If something required is blank, the form says
*Still needed: …*. When it is stored, setup step 2 opens.

**Next:** [3. Start the services](services.md)

## Changing it later

**Setup → Warehouses →** a warehouse **→ ⋯ → Edit the warehouse** opens the same form, with the
key and type fixed. Leave a box empty to keep what is stored. After a change the warehouse shows
**Not applied**, because the running semantic layer still has the old values, and **Setup** on
the rail shows a dot. A banner names what the compose file is behind on, with **Apply the
change…**, which opens three steps:

1. the lines to add, change or delete in the semantic layer's `docker-compose.yml`, the file you
   already run it from — a new password is written into them, in this page only;
2. `docker compose up -d` beside it;
3. **Check it now**, which asks the running Cube to query each changed warehouse. **Later**
   closes it and leaves the warehouse pending.

**Test connection** on a warehouse's page asks the running Cube to query the warehouse, so it does
prove the password. A test that passes settles a pending warehouse.

## More warehouses, and removing one

**Setup → Warehouses** lists every warehouse with its type, status, how many cubes and views
it has, and when it was last tested. **Add warehouse** opens the same form, up to eight in all.
A warehouse added here is pending until its lines are applied, as above, and is then built from
its own page: **Build the model**, on the default ref or another you pick. Each warehouse's page
shows its settings — a password only as *in your compose file* — and its tables, and lets you
test it, edit it, re-read its tables and add what is new
([When the warehouse changes](../user-guide/editing-the-model.md#when-the-warehouse-changes)),
or remove it.

Praxis keeps no password, so it never hands over a whole new file with one in. **Download compose
file** at the top of Setup → Warehouses is for a lost file: it writes every password as
`""  # fill in`.

A query reads one warehouse: Cube cannot join two. A question that needs two is answered in
steps — see [Questions across two warehouses](../user-guide/chat.md#questions-across-two-warehouses).

**Remove the warehouse** first lists what it affects: every ref holding its cubes and views,
refs that would be left empty, dashboard tiles that name it (deleted with it), Agents' prepared
queries that name it (left as they are, and they will fail), and unsaved edits to its files.
Type its key to confirm. Its lines then come out of the compose file through **Apply the
change…**, as above. If the removal stops part way, the warehouse shows **Removal
incomplete** and **Retry the removal** finishes it.
