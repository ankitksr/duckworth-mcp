# duckworth-mcp

Cricket analytics MCP server — ball-by-ball stats, records and insights powered by DuckDB.

Ask questions in plain English and get answers from 4.5 million deliveries across 9,000+ international and domestic matches. Think ESPNcricinfo's Statsguru, but conversational.

## What's inside

- **9,063 matches** (Tests, ODIs, T20Is) for men's and women's cricket (Dec 2001 – Mar 2026)
- **4.5M ball-by-ball deliveries** parsed from [Cricsheet](https://cricsheet.org) JSON archives
- **17,793 players** with optional metadata enrichment (batting hand, bowling style, playing role)
- **46 tools** across batting, bowling, fielding, matchups, phases, partnerships, DRS, tournaments, series, chases, venues, and more
- An `run_query` escape hatch for ad-hoc SQL when the structured tools don't cover your question

## Quick start

Requires Python 3.13+ and [uv](https://docs.astral.sh/uv/).

```bash
# Clone and install
git clone https://github.com/ankitksr/duckworth-mcp.git
cd duckworth-mcp
uv sync

# Ingest Cricsheet data (~15 min first time, downloads ~200 MB of ZIPs)
uv run duckworth-mcp ingest

# Enrich player metadata (batting hand, bowling style — optional but recommended)
uv run duckworth-mcp enrich

# Start the MCP server (stdio transport, for Claude Desktop / VS Code)
uv run duckworth-mcp serve
```

### Claude Desktop configuration

Add to your Claude Desktop `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "duckworth-mcp": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/duckworth-mcp", "duckworth-mcp", "serve"]
    }
  }
}
```

### HTTP transport

```bash
uv run duckworth-mcp serve --transport http --host 0.0.0.0 --port 8000
```

## CLI commands

| Command   | Description |
|-----------|-------------|
| `serve`   | Start the MCP server (default) |
| `ingest`  | Full pipeline: download Cricsheet data, parse, and load into DuckDB |
| `update`  | Incremental update: download latest data and add new matches only |
| `enrich`  | Enrich player metadata with batting/bowling styles from cricketdata |

### Options

```
--transport {stdio,http,sse}   MCP transport (default: stdio)
--host HOST                    HTTP host (default: 0.0.0.0)
--port PORT                    HTTP port (default: 8000)
--db PATH                      Path to DuckDB file (default: ./data/cricket.duckdb)
--csv PATH                     Path to player_meta.csv for enrichment (downloads if omitted)
```

## Data sources

### Cricsheet (primary)

All match data comes from [Cricsheet](https://cricsheet.org), which provides free ball-by-ball data in JSON format. Six ZIP archives are downloaded:

- `tests_male`, `odis_male`, `t20s_male`
- `tests_female`, `odis_female`, `t20s_female`

Coverage begins around Dec 2001 for Tests, Jun 2002 for ODIs, and Feb 2005 for T20Is. IPL matches are also ingested separately. Other domestic leagues (BBL, The Hundred, etc.) are available from Cricsheet but not yet included.

The player registry (`people.csv`) is also downloaded from Cricsheet, providing player IDs and cross-references to ESPNcricinfo and Cricbuzz.

### cricketdata R package (enrichment)

Cricsheet data does not include player attributes like batting hand or bowling style. The `enrich` command downloads `player_meta.csv` (sourced from the [cricketdata](https://github.com/ropenscilabs/cricketdata) R package, ~16K players) and updates the players table with:

| Column | Example values |
|--------|---------------|
| `batting_hand` | Right hand Bat, Left hand Bat |
| `bowling_style` | Right arm Fast, Slow Left arm Orthodox, Legbreak Googly |
| `bowling_style_broad` | Pace, Spin (derived) |
| `bowling_style_arm` | Right-arm Pace, Left-arm Spin, etc. (derived) |
| `playing_role` | Top order Batter, Bowler, Allrounder, Wicketkeeper Batter |

This enables the `get_style_matchup` tool — e.g., "How does Kohli bat against left-arm pace?" or "Bumrah's record against left-handers".

> **Note:** The MCP server must not be running when you enrich (DuckDB allows only one write connection). Stop the server first, run `enrich`, then restart.

## Database schema

Star schema with 14 tables:

**Dimension tables:** `players`, `venues`

**Core fact tables:** `matches`, `innings`, `deliveries`

**Derived tables:** `series`, `batting_scorecard`, `bowling_scorecard`, `partnerships`, `fall_of_wickets`, `milestones`, `drs_reviews`, `playing_xi`, `match_officials`

See [`src/duckworth_mcp/ingest/schema.sql`](src/duckworth_mcp/ingest/schema.sql) for the full DDL and [`src/duckworth_mcp/ingest/indexes.sql`](src/duckworth_mcp/ingest/indexes.sql) for analytical indexes.

## Tools

### Player stats
| Tool | Description |
|------|-------------|
| `search_players` | Find cricketers by name (partial matching) |
| `get_player_stats` | Career batting or bowling aggregates with filters |
| `get_player_comparison` | Side-by-side comparison of two players |
| `get_season_stats` | Year-by-year performance breakdown |

### Matches
| Tool | Description |
|------|-------------|
| `search_matches` | Find matches by team, venue, date, format |
| `get_match_scorecard` | Full scorecard with batting, bowling, fall of wickets |
| `get_playing_xi` | Playing XI for both teams with captain/keeper flags |
| `get_match_officials` | Umpires, TV umpires, match referee |

### Records and leaderboards
| Tool | Description |
|------|-------------|
| `get_batting_records` | Leaderboards: most runs, highest average, most centuries, etc. |
| `get_bowling_records` | Leaderboards: most wickets, best economy, most 5-wicket hauls, etc. |
| `get_fielding_stats` | Catches, stumpings, run-outs per fielder |

### Team and head-to-head
| Tool | Description |
|------|-------------|
| `get_head_to_head` | Team vs team W/L/D/T record |
| `get_team_form` | Recent form, win/loss streaks, average scores |
| `get_toss_analysis` | Bat-first vs chase win %, grouped by venue or team |

### Matchups
| Tool | Description |
|------|-------------|
| `get_matchup` | Batter vs bowler head-to-head, one-vs-all, or leaderboards |
| `get_style_matchup` | Performance vs pace/spin or vs left/right-handers (requires enrichment) |
| `get_pace_vs_spin` | Batter's record broken down by pace vs spin bowling |

### Phases and situations
| Tool | Description |
|------|-------------|
| `get_phase_stats` | Powerplay / middle / death overs performance |
| `get_situational_stats` | Chasing, setting, or pressure situation performance |

### Partnerships
| Tool | Description |
|------|-------------|
| `get_partnerships` | Highest batting partnerships |
| `get_partnership_records` | Best by wicket, most century stands, most prolific pairs |

### Milestones and progression
| Tool | Description |
|------|-------------|
| `get_match_milestones` | Centuries, fifties, 5-wicket hauls in a match or career |
| `get_milestone_timeline` | Chronological progression of a milestone type |
| `get_milestone_tracker` | Players closest to major career milestones |
| `get_innings_progression` | Over-by-over scoring breakdown for an innings |

### Series and tournaments
| Tool | Description |
|------|-------------|
| `search_series` | Find series by name, team, format, date |
| `get_series_detail` | Full series info with matches, top performers, milestones |
| `get_series_comparison` | Side-by-side comparison of two series |
| `get_series_records` | Highest totals, best individual performances, biggest wins |
| `get_tournament_summary` | Standings, top batters, top bowlers for a tournament |

### Venues
| Tool | Description |
|------|-------------|
| `get_venue_stats` | Average scores, batting/bowling character, bat-first win % |

### DRS
| Tool | Description |
|------|-------------|
| `get_drs_stats` | Review usage, success rates, overturned/umpire's call counts |
| `get_drs_records` | DRS leaderboards by team |
| `get_umpire_accuracy` | Umpire decision accuracy rates based on DRS outcomes |

### Analysis
| Tool | Description |
|------|-------------|
| `get_what_if` | Counterfactual: recalculate stats excluding opponents/venues/events |
| `get_emerging_players` | Players whose recent stats outperform career baseline |
| `get_discipline_stats` | Dot ball %, boundary %, wide rate, extras rate |
| `get_milestone_tracker` | Players closest to major career milestones |
| `get_declaration_patterns` | Test match declaration analysis: when, at what score, outcomes |

### Chases
| Tool | Description |
|------|-------------|
| `get_chase_analysis` | Team chase records: win %, average targets, highest successful chases |
| `get_chase_heroes` | Individual batting records in successful run chases |

### Knockouts
| Tool | Description |
|------|-------------|
| `get_knockout_stats` | Tournament knockout stage statistics (finals, semis, qualifiers) |
| `get_team_knockout_record` | Team win/loss record in knockout matches |

### Extras
| Tool | Description |
|------|-------------|
| `get_extras_analysis` | Extras breakdown (wides, no-balls, byes, leg-byes) by team/season |

### Player of the Match
| Tool | Description |
|------|-------------|
| `get_potm_leaderboard` | Player of the Match award leaderboards |

### Escape hatch
| Tool | Description |
|------|-------------|
| `run_query` | Ad-hoc read-only SQL (SELECT/WITH only, max 500 rows) |

### Common filters

Most tools accept these optional filters to narrow results:

- `match_type` — Test, ODI, T20 (also IT20, ODM, MDM)
- `gender` — male, female
- `team` / `opposition` — team names
- `venue` / `city` — venue or city (partial match)
- `season` — e.g., "2023/24"
- `event_name` — tournament/series name (partial match)
- `date_from` / `date_to` — ISO 8601 date range

## Known limitations

1. **Player enrichment coverage** — The cricketdata CSV covers ~16K of ~18K players (80%). Enrichment rates vary: batting hand (80%), bowling style (67%), playing role (27%). Players from associate nations and domestic leagues are less likely to have metadata.

2. **No live data** — All data is historical, sourced from Cricsheet file downloads. Use `update` to pull recently completed matches.

3. **DuckDB single-writer** — DuckDB allows only one write connection at a time. The MCP server must be stopped before running `ingest`, `update`, or `enrich`.

4. **Captain/keeper flags** — The `playing_xi` table includes `is_captain` and `is_keeper` columns, but Cricsheet JSON v2 does not annotate these. They remain `FALSE` for all entries.

## Architecture

```
src/duckworth_mcp/
  __main__.py          CLI entry point (serve | ingest | update | enrich)
  server.py            FastMCP server, mounts all tool modules
  db.py                DuckDB connection management and query helpers
  ingest/
    download.py        HTTP downloads from Cricsheet + cricketdata
    parser.py          JSON → flat dict parser for all match entities
    loader.py          Bulk CSV loader, series derivation, enrichment
    schema.sql         Full DDL (14 tables)
    indexes.sql        Analytical indexes (created after bulk load)
  tools/
    players.py         search_players, get_player_stats, comparison, seasons
    matches.py         search_matches, get_match_scorecard
    batting.py         get_batting_records
    bowling.py         get_bowling_records
    fielding.py        get_fielding_stats
    teams.py           head_to_head, toss_analysis, team_form
    venues.py          get_venue_stats
    matchups.py        get_matchup, get_style_matchup, get_pace_vs_spin
    phases.py          phase_stats, situational_stats
    partnerships.py    partnerships, partnership_records
    milestones.py      match_milestones, milestone_timeline
    series.py          search, detail, comparison, records
    tournaments.py     get_tournament_summary
    drs.py             drs_stats, drs_records, umpire_accuracy
    analysis.py        what_if, emerging_players, discipline, milestone_tracker, declarations
    progression.py     innings_progression
    chases.py          chase_analysis, chase_heroes
    knockouts.py       knockout_stats, team_knockout_record
    extras.py          extras_analysis
    potm.py            potm_leaderboard
    playing_xi.py      get_playing_xi
    officials.py       get_match_officials
    run_query.py       ad-hoc SQL
```

## Development

```bash
uv sync --group dev
uv run ruff check src/
uv run ruff format src/
uv run pytest
```

## Acknowledgements

- [Cricsheet](https://cricsheet.org) — the ball-by-ball data that makes this possible
- [cricketdata](https://github.com/ropenscilabs/cricketdata) R package — player metadata (batting/bowling styles, playing roles)
- [mavaali/cricket-mcp](https://github.com/mavaali/cricket-mcp) — the original cricket MCP server that inspired this project. The player enrichment pipeline and several tool designs draw from their work.

## License

MIT
