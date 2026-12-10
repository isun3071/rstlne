"""The web page's server: one page, a setup call, and a game per websocket. Model seats use the key in .env."""

from __future__ import annotations

import asyncio
import json
import os
import random
import threading
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from rstlne import settings
from rstlne.cli import build_players, clients, log_path, parse_seats, pick_puzzles
from rstlne.engine.puzzle import normalize
from rstlne.engine.rules import new_game
from rstlne.players.bot import versions
from rstlne.players.bot.player import BotPlayer, make_reader
from rstlne.players.hybrid import curves_for
from rstlne.web.reads import Judge
from rstlne.web.replay import list_logs, rebuilt, replay
from rstlne.web.session import WebGame, WebHuman

STATIC = Path(__file__).parent / "static"
MODEL_KINDS = {"llm", "decision", "hybrid"}


def default_deck(puzzles: Path = settings.ROOT / "puzzles") -> Path:
    """The deck the page plays: the mega deck when it's been built (python -m rstlne.decks mega), else dev.json."""
    mega = Path(puzzles) / "mega.json"
    return mega if mega.exists() else settings.ROOT / "puzzles" / "dev.json"


def deck_sources(path: Path) -> dict[tuple[str, bool], dict]:
    """Each puzzle's source in a deck file that records them (the mega deck), keyed by answer and bonus."""
    data = json.loads(Path(path).read_text())
    rows = data["puzzles"] if isinstance(data, dict) else data
    out = {}
    for p in rows:
        if isinstance(p, dict) and p.get("source"):
            try:
                out[(normalize(p["answer"]), bool(p.get("bonus", False)))] = p["source"]
            except (ValueError, KeyError):
                continue
    return out


def reap(games: dict[str, WebGame], timeout: float, now: float) -> list[str]:
    """Stop and forget every game no page has watched for `timeout` seconds: a game a human walked away from, or
    a models' game nobody is watching, which would otherwise keep spending API credits. Its log stays, unfinished
    if it was. Finished games are forgotten the same way. Returns the ids it stopped."""
    stopped = []
    for game_id, game in list(games.items()):
        if game.watchers == 0 and game.idle_since is not None and now - game.idle_since >= timeout:
            game.stop()
            games.pop(game_id, None)
            stopped.append(game_id)
    return stopped


class NewGame(BaseModel):
    seats: list[str]
    seed: int | None = None
    names: list[str | None] | None = None  # a nickname for each human seat, or none


NAME_LENGTH = 20


def nicknames(names: list[str | None] | None, kinds: list[str]) -> list[str | None]:
    """Each seat's nickname, trimmed: human seats only, printable, at most NAME_LENGTH characters."""
    names = list(names or []) + [None] * (len(kinds) - len(names or []))
    out = []
    for i, (name, kind) in enumerate(zip(names, kinds)):
        name = " ".join(str(name).split()) if name else ""
        if not name:
            out.append(None)
            continue
        if kind != "human":
            raise ValueError(f"seat {i + 1} isn't a human seat, so it can't take a nickname")
        if len(name) > NAME_LENGTH or not name.isprintable():
            raise ValueError(f"seat {i + 1}'s nickname must be at most {NAME_LENGTH} printable characters")
        out.append(name)
    return out


def rules_card(rules, spec, bonus_seconds: int) -> dict:
    """The values the page's rules sheet quotes, from config.toml and wheel.toml, so the sheet never drifts from them."""
    rounds = range(1, rules.main_rounds + 1)
    on = lambda field: [r for r in rounds if getattr(spec.overlay(r), field)]  # noqa: E731
    counts: dict[int, int] = {}
    for value in spec.envelopes:
        counts[value] = counts.get(value, 0) + 1
    return {
        "main_rounds": rules.main_rounds, "vowel_cost": rules.vowel_cost, "express_vowel_cost": rules.express_vowel_cost,
        "solve_minimum": rules.solve_minimum, "bonus_letters": list(rules.bonus_letters),
        "bonus_consonants": rules.bonus_consonants, "bonus_seconds": bonus_seconds,
        "free_play": spec.free_play, "million_center": spec.million_center, "mystery_face": spec.mystery_face,
        "mystery_prize": spec.mystery_prize, "express": spec.express,
        "tops": [spec.overlay(r).top for r in rounds],
        "wild_rounds": on("wild"), "million_rounds": on("million"), "mystery_rounds": on("mystery"),
        "express_rounds": on("express"),
        "envelopes": [{"value": v, "count": n} for v, n in sorted(counts.items())],
        "million_swap": list(spec.million_swap),
    }


def create_app(*, config: dict | None = None, puzzles_path: Path | None = None, log_dir: Path | None = None,
               pause: float | None = None, solve_pause: float | None = None, replays: bool = True,
               verbose: bool = False) -> FastAPI:
    """The app. `replays` serves the log folder's games for replay: right on this machine, never on a shared host."""
    config = config or settings.load_config()
    rules, spec = settings.load_rules(), settings.load_wheel()
    deck_path = Path(puzzles_path or default_deck())
    puzzles = settings.load_puzzles(deck_path)
    sources = deck_sources(deck_path)
    log_dir = Path(log_dir or settings.ROOT / "logs")
    pause = config["cli"]["model_pause"] if pause is None else pause
    solve_pause = config["cli"]["solve_pause"] if solve_pause is None else solve_pause
    games: dict[str, WebGame] = {}
    version = versions.current(config)  # the reader that reads every letter call is this bot version's
    # one reader for every read that has no bot seat's to use, and the reads it made of replays' logs
    reading = {"make": threading.Lock(), "lock": threading.Lock(), "reader": None, "cache": {}}

    def shared_reader():
        with reading["make"]:
            if reading["reader"] is None:
                reading["reader"] = make_reader(versions.knobs(version), version)
            return reading["reader"]

    def judge_for(players) -> Judge:
        """A game's judge reads with a bot seat's reader when one plays this version, on the game's own thread, or with
        the shared one: a reader keeps nothing between reads, and each copy of the word data takes a second to load."""
        reader = next((p.reader for p in players if isinstance(p, BotPlayer) and p.version == version), None)
        return Judge(reader or shared_reader(), version)

    app = FastAPI(title="rstlne", docs_url=None, redoc_url=None)
    app.state.idle_seconds = float(config.get("web", {}).get("idle_minutes", 5)) * 60
    app.state.sources, app.state.deck = sources, deck_path.name
    app.state.verbose = verbose  # every game shows the bot's working in its thoughts

    def reaper() -> None:  # every 30 seconds, stop the games nobody has watched for the idle window
        while True:
            time.sleep(30)
            reap(games, app.state.idle_seconds, time.monotonic())

    threading.Thread(target=reaper, daemon=True).start()
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def revalidate(request, call_next):
        """The page and its files: a browser checks for a newer copy on every load (an unchanged file still comes from
        its cache, by ETag), so an updated app.js reaches the page without a hard refresh."""
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/setup")
    def setup() -> dict:
        models = list(config.get("web", {}).get("models", []))
        return {
            "kinds": ["human", "bot", "llm", "hybrid", "decision"],
            "models": models,
            "hybrid_models": [m for m in models if all(c is not None for c in curves_for(config, m))],
            "decision_models": list(config.get("web", {}).get("decision_models", [])),
            "solver_model": config["decision"]["solver_model"],  # a decision seat's default; the page can name another
            "bot_version": versions.current(config),
            # a bot or hybrid seat may play one per part of play: a menu per part, each strategy with its words, in order
            "bot_strategies": versions.strategies_by_part(),
            "bonus_solve_seconds": config["cli"]["bonus_solve_seconds"],
            "rules": rules_card(rules, spec, config["cli"]["bonus_solve_seconds"]),
        }

    @app.post("/api/games")
    def create(new: NewGame) -> dict:
        try:
            seats = parse_seats(",".join(new.seats))
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        kinds = {kind for kind, _ in seats}
        try:
            names = nicknames(new.names, [kind for kind, _ in seats])
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        if kinds & MODEL_KINDS:
            load_dotenv(settings.ROOT / ".env")
            if not os.environ.get("OPENROUTER_API_KEY"):
                raise HTTPException(400, "model seats need OPENROUTER_API_KEY in .env")
        seed = new.seed if new.seed is not None else random.randrange(1_000_000)
        main, bonus = pick_puzzles(puzzles, rules.main_rounds, seed)
        path = log_path(log_dir, seed)
        try:
            client, decisions = clients(kinds, None, None)
            players = build_players(seats, rules, spec, config, client, decisions, path.stem)
            # with nobody at the table, the reader reads every letter call, a model's as well as a bot's
            judge = None if "human" in kinds else judge_for(players)
        except ValueError as err:
            path.unlink(missing_ok=True)
            raise HTTPException(400, str(err)) from None
        seconds = config["cli"]["bonus_solve_seconds"]
        players = [WebHuman(i, emit=lambda e: None, seconds=seconds, name=names[i]) if kind == "human" else p
                   for i, ((kind, _), p) in enumerate(zip(seats, players))]
        game_sources = {"rounds": [sources.get((p.answer, False)) for p in main], "bonus": sources.get((bonus.answer, True))}
        game = WebGame(new_game(seed, rules, spec, main, bonus), players, path, pause=pause, solve_pause=solve_pause,
                       sources=game_sources if any(game_sources["rounds"]) or game_sources["bonus"] else None,
                       verbose=verbose, judge=judge)
        game_id = uuid.uuid4().hex[:12]
        games[game_id] = game
        game.start()
        return {"id": game_id, "seed": seed}

    def log_file(name: str) -> Path:
        path = (log_dir / name).resolve()
        if path.parent != log_dir.resolve() or path.suffix != ".jsonl":
            raise HTTPException(400, "replays read game logs in the log folder only")
        if not path.is_file():
            raise HTTPException(404, f"no log named {name}")
        return path

    @app.get("/api/logs")
    def logs() -> dict:
        if not replays:
            raise HTTPException(404, "replays are off")
        return {"folder": str(log_dir), "logs": list_logs(log_dir)}

    @app.get("/api/logs/{name}")
    def replay_log(name: str) -> dict:
        if not replays:
            raise HTTPException(404, "replays are off")
        try:
            return replay(log_file(name))
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    @app.get("/api/logs/{name}/reads")
    def log_reads(name: str) -> dict:
        """The bot's read for a log that doesn't keep it, an older log or a game a human played: the reader's read of
        every letter call, and each bot's read of its opponents. One game takes a few seconds; the latest few are kept."""
        if not replays:
            raise HTTPException(404, "replays are off")
        path = log_file(name)
        key = (path.name, path.stat().st_mtime_ns)
        reader = shared_reader()
        with reading["lock"]:
            if key not in reading["cache"]:
                try:
                    got = rebuilt(path, Judge(reader, version))
                except ValueError as err:
                    raise HTTPException(422, str(err)) from None
                reading["cache"] = {**dict(list(reading["cache"].items())[-7:]), key: got}
            return reading["cache"][key]

    @app.delete("/api/games/{game_id}")
    def close(game_id: str) -> dict:
        game = games.pop(game_id, None)
        if game:
            game.stop()
        return {"closed": game is not None}

    @app.websocket("/api/games/{game_id}")
    async def play(ws: WebSocket, game_id: str) -> None:
        game = games.get(game_id)
        await ws.accept()
        if game is None:
            await ws.send_json({"type": "failed", "text": "That game has ended: no page watched it for a while, or the server restarted. Its log is in Replays."})
            await ws.close()
            return
        sub = game.subscribe()

        async def send() -> None:
            while True:
                event = await asyncio.to_thread(game.next_event, sub, 0.5)
                if event is not None:
                    await ws.send_json(event)

        async def receive() -> None:
            while True:
                message = await ws.receive_json()
                if isinstance(message, dict) and message.get("control") in ("retry", "skip"):
                    game.control(message["control"])
                elif isinstance(message, dict) and isinstance(message.get("command"), str):
                    seat = message.get("seat")
                    game.submit(message["command"], seat if isinstance(seat, int) else None)

        tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for task in tasks:
                task.cancel()
            game.unsubscribe(sub)

    return app
