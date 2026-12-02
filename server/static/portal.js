"use strict";

function gameCard(game) {
  const article = document.createElement("article");
  article.className = "card";
  const title = document.createElement("h2");
  title.textContent = game.title;
  const details = document.createElement("dl");
  const size = game.size >= 1048576
    ? (game.size / 1048576).toFixed(1) + " MiB"
    : (game.size / 1024).toFixed(1) + " KiB";
  const values = [
    ["Version", game.version], ["Package size", size], ["Status", game.status],
    ["Release date (UTC)", game.release_at ?? "Unscheduled"]
  ];
  for (const [label, value] of values) {
    const term = document.createElement("dt");
    term.textContent = label;
    const description = document.createElement("dd");
    description.textContent = value;
    details.append(term, description);
  }
  const download = document.createElement("a");
  download.className = "primary download";
  download.href = "/games/" + encodeURIComponent(game.id) + "/download";
  download.textContent = "Download encrypted package";
  article.append(title, details, download);
  return article;
}

async function loadGames() {
  const feedback = document.getElementById("feedback");
  try {
    const response = await fetch("/games/catalog", {cache: "no-store"});
    if (!response.ok) throw new Error();
    const {games} = await response.json();
    const container = document.getElementById("published-games");
    container.replaceChildren(...games.map(gameCard));
    feedback.textContent = games.length ? "" : "No games have been published.";
  } catch {
    feedback.textContent = "The catalog could not be loaded. Refresh to try again.";
  }
}

loadGames();
