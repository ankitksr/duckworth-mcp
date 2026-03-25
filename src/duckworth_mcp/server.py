"""Main MCP server — composes all tool modules."""

from fastmcp import FastMCP

from duckworth_mcp.db import db_lifespan
from duckworth_mcp.tools.analysis import analysis_tools
from duckworth_mcp.tools.batting import batting_tools
from duckworth_mcp.tools.bowling import bowling_tools
from duckworth_mcp.tools.chases import chase_tools
from duckworth_mcp.tools.drs import drs_tools
from duckworth_mcp.tools.extras import extras_tools
from duckworth_mcp.tools.knockouts import knockout_tools
from duckworth_mcp.tools.eras import era_tools
from duckworth_mcp.tools.fielding import fielding_tools
from duckworth_mcp.tools.matches import match_tools
from duckworth_mcp.tools.matchups import matchup_tools
from duckworth_mcp.tools.milestones import milestone_tools
from duckworth_mcp.tools.officials import officials_tools
from duckworth_mcp.tools.partnerships import partnership_tools
from duckworth_mcp.tools.phases import phase_tools
from duckworth_mcp.tools.players import player_tools
from duckworth_mcp.tools.playing_xi import playing_xi_tools
from duckworth_mcp.tools.potm import potm_tools
from duckworth_mcp.tools.progression import progression_tools
from duckworth_mcp.tools.run_query import query_tools
from duckworth_mcp.tools.series import series_tools
from duckworth_mcp.tools.teams import team_tools
from duckworth_mcp.tools.tournaments import tournament_tools
from duckworth_mcp.tools.venues import venue_tools

mcp = FastMCP(
    name="duckworth-mcp",
    instructions=(
        "Cricket analytics MCP server powered by DuckDB with comprehensive ball-by-ball "
        "data from Cricsheet. Covers 21,000+ international and domestic cricket matches "
        "across Tests, ODIs, T20Is, IPL, BBL, The Hundred, and other T20 leagues. "
        "Query cricket batting, bowling, fielding, and partnership statistics. "
        "Use search_players to find player IDs before querying cricket stats. "
        "Most tools accept common filters: match_type, gender, team, opposition, "
        "venue, city, season, event_name, date_from, date_to."
    ),
    lifespan=db_lifespan,
)

# Mount all tool modules
mcp.mount(player_tools)
mcp.mount(match_tools)
mcp.mount(batting_tools)
mcp.mount(bowling_tools)
mcp.mount(fielding_tools)
mcp.mount(team_tools)
mcp.mount(venue_tools)
mcp.mount(matchup_tools)
mcp.mount(phase_tools)
mcp.mount(tournament_tools)
mcp.mount(analysis_tools)
mcp.mount(progression_tools)
mcp.mount(series_tools)
mcp.mount(partnership_tools)
mcp.mount(milestone_tools)
mcp.mount(era_tools)
mcp.mount(drs_tools)
mcp.mount(playing_xi_tools)
mcp.mount(officials_tools)
mcp.mount(query_tools)
mcp.mount(potm_tools)
mcp.mount(knockout_tools)
mcp.mount(extras_tools)
mcp.mount(chase_tools)
