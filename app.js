const state = {
  season: null,
  filteredMatches: [],
  filteredBalls: [],
};

const TEAM_LOGOS = {
  "Chennai Super Kings": "./assets/logos/csk.png",
  "Delhi Capitals": "./assets/logos/dc.png",
  "Gujarat Titans": "./assets/logos/gt.png",
  "Kolkata Knight Riders": "./assets/logos/kkr.png",
  "Lucknow Super Giants": "./assets/logos/lsg.png",
  "Mumbai Indians": "./assets/logos/mi.png",
  "Punjab Kings": "./assets/logos/pbks.png",
  "Rajasthan Royals": "./assets/logos/rr.png",
  "Royal Challengers Bengaluru": "./assets/logos/rcb.png",
  "Royal Challengers Bangalore": "./assets/logos/rcb.png",
  "Sunrisers Hyderabad": "./assets/logos/srh.png",
};

const elements = {
  generationPill: document.querySelector("#generation-pill"),
  seasonStatus: document.querySelector("#season-status"),
  summaryMatches: document.querySelector("#summary-matches"),
  summaryBalls: document.querySelector("#summary-balls"),
  summaryRuns: document.querySelector("#summary-runs"),
  summaryWickets: document.querySelector("#summary-wickets"),
  spotlightCopy: document.querySelector("#spotlight-copy"),
  battingLeaders: document.querySelector("#batting-leaders"),
  bowlingLeaders: document.querySelector("#bowling-leaders"),
  dotBallLeaders: document.querySelector("#dot-ball-leaders"),
  teamGrid: document.querySelector("#team-grid"),
  teamLogoRail: document.querySelector("#team-logo-rail"),
  matchGrid: document.querySelector("#match-grid"),
  ballFeed: document.querySelector("#ball-feed"),
  matchFilter: document.querySelector("#match-filter"),
  ballFilter: document.querySelector("#ball-filter"),
  jumpMatches: document.querySelector("#jump-matches"),
  jumpFeed: document.querySelector("#jump-feed"),
  // Analytics
  phaseStats: document.querySelector("#phase-stats"),
  impactLeaders: document.querySelector("#impact-leaders"),
  economyLeaders: document.querySelector("#economy-leaders"),
  strikeRateLeaders: document.querySelector("#strike-rate-leaders"),
};

function formatNumber(value) {
  return new Intl.NumberFormat("en-IN").format(Number(value || 0));
}

function formatNullableMetric(value, fallback = "Unavailable") {
  return value === null || value === undefined ? fallback : formatNumber(value);
}

function formatDate(value) {
  if (!value) return "Date unavailable";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
}

function formatRelative(value) {
  if (!value) return "Unknown refresh";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const deltaMs = Date.now() - parsed.getTime();
  const deltaHours = Math.round(deltaMs / (1000 * 60 * 60));
  if (deltaHours < 1) return "Updated less than an hour ago";
  if (deltaHours < 24) return `Updated ${deltaHours}h ago`;
  const deltaDays = Math.round(deltaHours / 24);
  return `Updated ${deltaDays}d ago`;
}

function getTeamLogo(teamName) {
  return TEAM_LOGOS[teamName] || "";
}

function normalizeSeason(payload) {
  return {
    generated_at: payload.generated_at,
    season_complete: Boolean(payload.season_complete),
    summary: payload.summary || {
      matches_discovered: 0,
      matches_with_data: 0,
      balls: 0,
      runs: 0,
      wickets: 0,
      top_batters: [],
      top_bowlers: [],
      top_dot_ball_batters: [],
      dot_balls: 0,
      teams: [],
    },
    matches: Array.isArray(payload.matches) ? payload.matches : [],
    balls: Array.isArray(payload.balls) ? payload.balls : [],
    errors: Array.isArray(payload.errors) ? payload.errors : [],
    analytics: payload.analytics || null,
  };
}

async function loadSeason() {
  const response = await fetch("./data/season.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`Failed to load season snapshot: ${response.status}`);
  const payload = await response.json();
  return normalizeSeason(payload);
}

function renderSummary(season) {
  elements.generationPill.textContent = formatRelative(season.generated_at);
  elements.seasonStatus.textContent = season.season_complete ? "Season complete" : "Daily refresh active";
  elements.summaryMatches.textContent = formatNumber(season.summary.matches_with_data);
  elements.summaryBalls.textContent = formatNumber(season.summary.balls);
  elements.summaryRuns.textContent = formatNumber(season.summary.runs);
  elements.summaryWickets.textContent = formatNumber(season.summary.wickets);

  const bestBatter = season.summary.top_batters?.[0];
  const bestBowler = season.summary.top_bowlers?.[0];
  const bestDotBallBatter = season.summary.top_dot_ball_batters?.[0];
  const bestTeam = season.summary.teams?.[0];
  const lines = [
    `${formatNumber(season.summary.matches_with_data)} matches are currently represented in this local archive, with ${formatNumber(season.summary.runs)} total runs and ${formatNumber(season.summary.wickets)} wickets from scorecard data.`,
  ];

  if (bestBatter) lines.push(`${bestBatter.name} leads the batting chart with ${formatNumber(bestBatter.value)} runs.`);
  if (bestBowler) lines.push(`${bestBowler.name} has the most wickets so far with ${formatNumber(bestBowler.value)} dismissals.`);
  if (bestDotBallBatter) {
    lines.push(`${bestDotBallBatter.name} has suffered the most silence with ${formatNumber(bestDotBallBatter.value)} dot balls faced.`);
  } else {
    lines.push("Dot-ball trolling is disabled for now because the current CricketData response does not expose ball-by-ball rows on this key.");
  }
  if (bestTeam && bestTeam.dot_balls_faced != null) {
    lines.push(`${bestTeam.name} wins the satirical nature award by facing ${formatNumber(bestTeam.dot_balls_faced)} dot balls.`);
  }
  if (season.errors.length) lines.push(`Source issues recorded in the latest run: ${season.errors.length}. The dashboard stays readable even when ESPN is flaky.`);

  elements.spotlightCopy.textContent = lines.join(" ");
}

function renderLeaderList(container, entries, suffix) {
  if (!entries?.length) {
    container.className = "leader-list empty-state";
    container.textContent = "No data yet.";
    return;
  }

  container.className = "leader-list";
  container.innerHTML = entries
    .map(
      (entry, index) => `
        <article class="leader-item">
          <div class="leader-rank">${index + 1}</div>
          <div>
            <div class="leader-name">${entry.name}</div>
            <div class="team-note">${suffix}</div>
          </div>
          <div class="leader-value">${formatNumber(entry.value)}</div>
        </article>
      `
    )
    .join("");
}

function renderLogoRail(teams) {
  const logos = teams
    .map((team) => {
      const logo = getTeamLogo(team.name);
      if (!logo) return "";
      return `<div class="logo-chip" title="${team.name}"><img src="${logo}" alt="${team.name} logo"></div>`;
    })
    .filter(Boolean);

  elements.teamLogoRail.innerHTML = logos.join("");
}

function renderTeams(teams) {
  if (!teams?.length) {
    elements.teamGrid.className = "team-grid empty-state";
    elements.teamGrid.textContent = "No team data yet.";
    return;
  }

  elements.teamGrid.className = "team-grid";
  elements.teamGrid.innerHTML = teams
    .map(
      (team) => `
        <article class="team-card">
          <div class="team-heading">
            ${getTeamLogo(team.name) ? `<img class="team-logo" src="${getTeamLogo(team.name)}" alt="${team.name} logo">` : ""}
            <div>
              <div class="eyebrow">Team ledger</div>
              <div class="team-name">${team.name}</div>
            </div>
          </div>
          <div class="team-metrics">
            <div class="metric">
              <span class="label">Wins</span>
              <strong>${formatNumber(team.wins)}</strong>
            </div>
            <div class="metric">
              <span class="label">Matches</span>
              <strong>${formatNumber(team.matches)}</strong>
            </div>
            <div class="metric">
              <span class="label">Runs</span>
              <strong>${formatNumber(team.runs)}</strong>
            </div>
            <div class="metric">
              <span class="label">Wickets lost</span>
              <strong>${formatNumber(team.wickets_lost)}</strong>
            </div>
            <div class="metric">
              <span class="label">Dot balls faced</span>
              <strong>${formatNullableMetric(team.dot_balls_faced)}</strong>
            </div>
            <div class="metric">
              <span class="label">Dot balls bowled</span>
              <strong>${formatNullableMetric(team.dot_balls_bowled)}</strong>
            </div>
          </div>
          <p class="team-note">
            ${team.nature_points == null
          ? "Satirical nature contribution is unavailable until ball-by-ball data is exposed by the provider."
          : `Satirical nature contribution score: ${formatNumber(team.nature_points)}. ${team.dot_balls_faced > team.dot_balls_bowled ? "This batting group has spent a suspicious amount of time communing with untouched deliveries." : "This side has spread the silence around rather than hoarding it."}`
        }
          </p>
        </article>
      `
    )
    .join("");
}

function renderMatches(matches) {
  if (!matches?.length) {
    elements.matchGrid.className = "match-grid empty-state";
    elements.matchGrid.textContent = "No matches found.";
    return;
  }

  elements.matchGrid.className = "match-grid";
  elements.matchGrid.innerHTML = matches
    .map((match) => {
      const teams = (match.teams || [])
        .map((team) => {
          const logo = getTeamLogo(team);
          return `<span class="team-badge">${logo ? `<img class="match-team-logo" src="${logo}" alt="${team} logo">` : ""}${team}</span>`;
        })
        .join("");
      return `
        <article class="match-card">
          <div>
            <div class="eyebrow">Match ${match.match_id}</div>
            <div class="match-title">${match.title || match.short_name || "Untitled match"}</div>
          </div>
          <div class="match-teams">${teams || '<span class="team-badge">Teams unavailable</span>'}</div>
          <div class="match-meta">
            <span class="meta-chip">${match.status || "Unknown"}</span>
            <span class="meta-chip">${formatDate(match.date)}</span>
            <span class="meta-chip">${match.venue || "Venue unavailable"}</span>
          </div>
          <p class="match-copy">
            ${formatNumber(match.balls || 0)} balls, ${formatNumber(match.total_runs || 0)} runs, ${formatNumber(match.total_wickets || 0)} wickets.
            ${match.winner ? `${match.winner} marked as winner.` : "Winner not resolved in current snapshot."}
          </p>
        </article>
      `;
    })
    .join("");
}

function renderBallFeed(rows) {
  if (!rows?.length) {
    elements.ballFeed.className = "ball-feed empty-state";
    elements.ballFeed.textContent = "No ball-by-ball rows found.";
    return;
  }

  elements.ballFeed.className = "ball-feed";
  elements.ballFeed.innerHTML = rows
    .slice(0, 400)
    .map(
      (row) => `
        <article class="ball-card">
          <div class="feed-meta">
            <span class="meta-chip">${row.match_title || row.match_id}</span>
            <span class="meta-chip">Innings ${row.inning ?? "?"}</span>
            <span class="meta-chip">Over ${row.over ?? "?"}.${row.ball ?? "?"}</span>
            <span class="meta-chip">${row.batting_team || "Batting team unknown"}</span>
          </div>
          <p class="feed-text">${row.description || "No delivery description available."}</p>
          <div class="feed-meta">
            <span class="meta-chip">Bat ${row.batsman || "Unknown"}</span>
            <span class="meta-chip">Bowl ${row.bowler || "Unknown"}</span>
            <span class="meta-chip">${formatNumber((row.runs || 0) + (row.extras || 0))} runs</span>
            ${Number(row.is_wicket) ? '<span class="meta-chip">Wicket</span>' : ""}
          </div>
        </article>
      `
    )
    .join("");
}

function applyFilters() {
  const matchQuery = elements.matchFilter.value.trim().toLowerCase();
  const ballQuery = elements.ballFilter.value.trim().toLowerCase();

  const matches = state.season.matches.filter((match) => {
    if (!matchQuery) return true;
    return [
      match.title,
      match.short_name,
      match.venue,
      match.status,
      ...(match.teams || []),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(matchQuery);
  });

  const balls = state.season.balls.filter((row) => {
    if (!ballQuery) return true;
    return [
      row.match_title,
      row.match_id,
      row.batting_team,
      row.batsman,
      row.bowler,
      row.description,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(ballQuery);
  });

  state.filteredMatches = matches;
  state.filteredBalls = balls;
  renderMatches(matches);
  renderBallFeed(balls);
}

function bindEvents() {
  elements.matchFilter.addEventListener("input", applyFilters);
  elements.ballFilter.addEventListener("input", applyFilters);
  elements.jumpMatches.addEventListener("click", () => {
    document.querySelector("#matches-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  elements.jumpFeed.addEventListener("click", () => {
    document.querySelector("#feed-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
}

function renderError(message) {
  elements.generationPill.textContent = "Snapshot unavailable";
  elements.seasonStatus.textContent = "Waiting for data";
  elements.spotlightCopy.textContent = message;
}

// ---------------------------------------------------------------------------
// Analytics renderers
// ---------------------------------------------------------------------------

function renderPhaseStats(phaseData) {
  const el = elements.phaseStats;
  if (!phaseData || !Object.keys(phaseData).length) {
    el.className = "phase-grid empty-state";
    el.textContent = "Phase data unavailable — requires ball-by-ball source.";
    return;
  }

  el.className = "phase-grid";
  const phases = ["Powerplay", "Middle", "Death"];
  const phaseLabels = { Powerplay: "PP (1-6)", Middle: "MID (7-15)", Death: "DEATH (16-20)" };
  const phaseColors = { Powerplay: "var(--clr-accent, #6366f1)", Middle: "var(--clr-amber, #f59e0b)", Death: "var(--clr-red, #ef4444)" };

  let html = "";
  for (const team of Object.keys(phaseData)) {
    html += `<div class="phase-team-row">`;
    html += `<div class="phase-team-name">${team}</div>`;
    html += `<div class="phase-columns">`;
    for (const phase of phases) {
      const d = phaseData[team][phase] || {};
      const dotPct = d.dot_pct || 0;
      html += `
        <div class="phase-col">
          <div class="phase-label" style="color:${phaseColors[phase]}">${phaseLabels[phase]}</div>
          <div class="phase-metric"><strong>${formatNumber(d.runs || 0)}</strong> runs</div>
          <div class="phase-metric"><strong>${d.wickets || 0}</strong> wkts</div>
          <div class="phase-metric"><strong>${d.balls || 0}</strong> balls</div>
          <div class="phase-dot-bar">
            <div class="phase-dot-fill" style="width:${dotPct}%;background:${phaseColors[phase]}"></div>
          </div>
          <div class="phase-dot-label">${dotPct}% dots</div>
        </div>`;
    }
    html += `</div></div>`;
  }
  el.innerHTML = html;
}

function renderImpactLeaders(impactData) {
  const el = elements.impactLeaders;
  if (!impactData?.length) {
    el.className = "leader-list empty-state";
    el.textContent = "Impact data unavailable.";
    return;
  }
  el.className = "leader-list";
  el.innerHTML = impactData
    .map(
      (entry, i) => `
      <article class="leader-item">
        <div class="leader-rank">${i + 1}</div>
        <div>
          <div class="leader-name">${entry.name}</div>
          <div class="team-note">Bat: ${entry.batting_impact} · Bowl: ${entry.bowling_impact}</div>
        </div>
        <div class="leader-value">${entry.total_impact}</div>
      </article>`
    )
    .join("");
}

function renderEconomyLeaders(economyData) {
  const el = elements.economyLeaders;
  if (!economyData?.length) {
    el.className = "leader-list empty-state";
    el.textContent = "Economy data unavailable.";
    return;
  }
  el.className = "leader-list";
  el.innerHTML = economyData
    .map(
      (entry, i) => `
      <article class="leader-item">
        <div class="leader-rank">${i + 1}</div>
        <div>
          <div class="leader-name">${entry.name}</div>
          <div class="team-note">${entry.overs} overs · ${entry.runs_conceded} runs</div>
        </div>
        <div class="leader-value">${entry.economy}</div>
      </article>`
    )
    .join("");
}

function renderStrikeRateLeaders(srData) {
  const el = elements.strikeRateLeaders;
  if (!srData?.length) {
    el.className = "leader-list empty-state";
    el.textContent = "Strike rate data unavailable.";
    return;
  }
  el.className = "leader-list";
  el.innerHTML = srData
    .map(
      (entry, i) => `
      <article class="leader-item">
        <div class="leader-rank">${i + 1}</div>
        <div>
          <div class="leader-name">${entry.name}</div>
          <div class="team-note">${entry.runs} runs · ${entry.balls_faced} balls</div>
        </div>
        <div class="leader-value">${entry.strike_rate}</div>
      </article>`
    )
    .join("");
}

async function boot() {
  bindEvents();
  try {
    state.season = await loadSeason();
    renderSummary(state.season);
    renderLeaderList(elements.battingLeaders, state.season.summary.top_batters, "Most runs");
    renderLeaderList(elements.bowlingLeaders, state.season.summary.top_bowlers, "Most wickets");
    renderLeaderList(elements.dotBallLeaders, state.season.summary.top_dot_ball_batters, "Most dot balls faced");
    renderLogoRail(state.season.summary.teams);
    renderTeams(state.season.summary.teams);
    // Analytics
    if (state.season.analytics) {
      renderPhaseStats(state.season.analytics.phase_stats);
      renderImpactLeaders(state.season.analytics.impact_scores);
      renderEconomyLeaders(state.season.analytics.economy_leaders);
      renderStrikeRateLeaders(state.season.analytics.strike_rate_leaders);
    }
    applyFilters();
  } catch (error) {
    console.error(error);
    renderError("The local season snapshot is not available yet. Run the scraper once or wait for the scheduled cron job to populate data.");
  }
}

boot();
