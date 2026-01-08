"""Main orchestrator and CLI for HLTV Parser."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import structlog
import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from src.config import Settings, get_settings
from src.db import SupabaseClient
from src.http import FlareSolverrClient
from src.scrapers import MatchScraper, RankingsScraper, ResultsScraper
from src.utils.logging import setup_logging

app = typer.Typer(
    name="hltv-parser",
    help="HLTV Match Metadata Parser for Top-50 Teams",
    add_completion=False,
)
console = Console()
logger = structlog.get_logger(__name__)


class Orchestrator:
    """Main orchestrator for scraping pipeline."""

    def __init__(self, settings: Optional[Settings] = None):
        """Initialize orchestrator.

        Args:
            settings: Application settings.
        """
        self.settings = settings or get_settings()
        self.db = SupabaseClient(self.settings)
        self._http: Optional[FlareSolverrClient] = None

    async def __aenter__(self):
        """Async context manager entry."""
        self._http = FlareSolverrClient(self.settings)
        await self._http.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self._http:
            await self._http.__aexit__(exc_type, exc_val, exc_tb)

    @property
    def http(self) -> FlareSolverrClient:
        """Get HTTP client."""
        if self._http is None:
            raise RuntimeError("Orchestrator not initialized. Use async context manager.")
        return self._http

    async def scrape_rankings(self, year: Optional[int] = None) -> dict:
        """Scrape all rankings for a year.

        Args:
            year: Target year.

        Returns:
            Summary statistics.
        """
        year = year or self.settings.target_year
        scraper = RankingsScraper(self.http, self.db, self.settings)

        teams, rankings = await scraper.scrape(year)

        return {
            "year": year,
            "teams_found": len(teams),
            "rankings_saved": len(rankings),
            "metrics": scraper.get_metrics(),
        }

    async def scrape_team_results(
        self,
        team_id: int,
        resume: bool = True,
    ) -> dict:
        """Scrape results for a single team.

        Args:
            team_id: Team ID to scrape.
            resume: Whether to resume from last position.

        Returns:
            Summary statistics.
        """
        scraper = ResultsScraper(self.http, self.db, self.settings)

        # Check for existing progress
        start_page = 1
        if resume:
            progress = await self.db.get_scraping_progress(team_id)
            if progress and not progress.get("completed"):
                start_page = progress.get("current_page", 1)
                logger.info(
                    "resuming_from_page",
                    team_id=team_id,
                    page=start_page,
                )

        matches = await scraper.scrape(team_id, start_page)

        return {
            "team_id": team_id,
            "matches_found": len(matches),
            "metrics": scraper.get_metrics(),
        }

    async def scrape_all_team_results(
        self,
        team_ids: Optional[list[int]] = None,
        max_concurrent: int = 1,
    ) -> dict:
        """Scrape results for all teams.

        Args:
            team_ids: List of team IDs (None = all from DB).
            max_concurrent: Max concurrent team scrapes.

        Returns:
            Summary statistics.
        """
        if team_ids is None:
            teams = await self.db.get_all_teams()
            team_ids = [t["team_id"] for t in teams]

        logger.info("scraping_all_team_results", team_count=len(team_ids))

        all_matches = []
        errors = []

        for team_id in team_ids:
            try:
                result = await self.scrape_team_results(team_id)
                all_matches.extend([result])
                logger.info(
                    "team_results_done",
                    team_id=team_id,
                    matches=result["matches_found"],
                )
            except Exception as e:
                errors.append({"team_id": team_id, "error": str(e)})
                logger.error("team_results_failed", team_id=team_id, error=str(e))

        return {
            "teams_processed": len(team_ids),
            "teams_with_errors": len(errors),
            "errors": errors,
        }

    async def scrape_match_details(
        self,
        match_ids: Optional[list[int]] = None,
        batch_size: int = 100,
    ) -> dict:
        """Scrape details for matches.

        Args:
            match_ids: List of match IDs (None = matches without details).
            batch_size: Batch size.

        Returns:
            Summary statistics.
        """
        scraper = MatchScraper(self.http, self.db, self.settings)

        if match_ids is None:
            # Get matches that need details
            matches = await self.db.get_matches_without_details(limit=1000)
            match_ids = [m["match_id"] for m in matches]

        if not match_ids:
            logger.info("no_matches_to_scrape")
            return {"matches_processed": 0}

        logger.info("scraping_match_details", count=len(match_ids))

        results = await scraper.scrape_batch(match_ids, batch_size)

        return {
            "matches_processed": len(match_ids),
            "matches_success": len(results),
            "metrics": scraper.get_metrics(),
        }

    async def run_full_pipeline(self) -> dict:
        """Run the complete scraping pipeline.

        Returns:
            Summary of all operations.
        """
        results = {
            "started_at": datetime.utcnow().isoformat(),
            "year": self.settings.target_year,
            "steps": {},
        }

        # Step 1: Scrape rankings
        logger.info("step_1_rankings")
        results["steps"]["rankings"] = await self.scrape_rankings()

        # Step 2: Get unique team IDs from rankings
        teams = await self.db.get_all_teams()
        team_ids = [t["team_id"] for t in teams]
        logger.info("unique_teams", count=len(team_ids))

        # Step 3: Scrape results for each team
        logger.info("step_2_results")
        results["steps"]["results"] = await self.scrape_all_team_results(team_ids)

        # Step 4: Scrape match details
        logger.info("step_3_match_details")
        results["steps"]["match_details"] = await self.scrape_match_details()

        results["completed_at"] = datetime.utcnow().isoformat()

        # Final stats
        results["final_stats"] = await self.db.get_stats()

        return results

    async def export_to_jsonl(self, output_dir: Path) -> dict:
        """Export data to JSONL files.

        Args:
            output_dir: Output directory.

        Returns:
            Export summary.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")

        exports = {}

        # Export teams
        teams = await self.db.get_all_teams()
        teams_file = output_dir / f"teams_{timestamp}.jsonl"
        with open(teams_file, "w") as f:
            for team in teams:
                f.write(json.dumps(team) + "\n")
        exports["teams"] = {"file": str(teams_file), "count": len(teams)}

        # Export rankings
        # Note: Would need to add a method to get all rankings
        # rankings = await self.db.get_all_rankings()
        # ...

        logger.info("export_complete", exports=exports)
        return exports


# CLI Commands


@app.command()
def rankings(
    year: int = typer.Option(2025, "--year", "-y", help="Target year"),
):
    """Scrape weekly rankings for Top-50 teams."""
    setup_logging()

    async def run():
        async with Orchestrator() as orch:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                console=console,
            ) as progress:
                task = progress.add_task(f"Scraping rankings for {year}...", total=None)
                result = await orch.scrape_rankings(year)
                progress.update(task, completed=True)

            console.print(f"\n[green]✓[/green] Found {result['teams_found']} unique teams")
            console.print(f"[green]✓[/green] Saved {result['rankings_saved']} rankings")

    asyncio.run(run())


@app.command()
def results(
    team_id: Optional[int] = typer.Option(None, "--team", "-t", help="Specific team ID"),
    all_teams: bool = typer.Option(False, "--all", "-a", help="Scrape all teams"),
):
    """Scrape match results from team pages."""
    setup_logging()

    if not team_id and not all_teams:
        console.print("[red]Error:[/red] Specify --team ID or --all")
        raise typer.Exit(1)

    async def run():
        async with Orchestrator() as orch:
            if team_id:
                result = await orch.scrape_team_results(team_id)
                console.print(
                    f"\n[green]✓[/green] Found {result['matches_found']} matches for team {team_id}"
                )
            else:
                result = await orch.scrape_all_team_results()
                console.print(
                    f"\n[green]✓[/green] Processed {result['teams_processed']} teams"
                )
                if result["teams_with_errors"]:
                    console.print(
                        f"[yellow]![/yellow] {result['teams_with_errors']} teams had errors"
                    )

    asyncio.run(run())


@app.command()
def matches(
    match_id: Optional[int] = typer.Option(None, "--match", "-m", help="Specific match ID"),
    batch_size: int = typer.Option(100, "--batch", "-b", help="Batch size"),
):
    """Scrape detailed match information."""
    setup_logging()

    async def run():
        async with Orchestrator() as orch:
            if match_id:
                from src.scrapers import MatchScraper

                scraper = MatchScraper(orch.http, orch.db, orch.settings)
                result = await scraper.scrape(match_id)
                if result:
                    console.print(f"\n[green]✓[/green] Scraped match {match_id}")
                    console.print(f"  Teams: {result.team1_id} vs {result.team2_id}")
                    console.print(f"  Demo available: {result.has_demo}")
                else:
                    console.print(f"[red]✗[/red] Failed to scrape match {match_id}")
            else:
                result = await orch.scrape_match_details(batch_size=batch_size)
                console.print(
                    f"\n[green]✓[/green] Processed {result['matches_processed']} matches"
                )
                console.print(
                    f"[green]✓[/green] Successfully scraped {result['matches_success']}"
                )

    asyncio.run(run())


@app.command()
def pipeline():
    """Run the complete scraping pipeline."""
    setup_logging()

    console.print("[bold]HLTV Parser - Full Pipeline[/bold]\n")
    console.print("This will scrape:")
    console.print("  1. Weekly rankings for all weeks in target year")
    console.print("  2. Match results for all Top-50 teams")
    console.print("  3. Detailed information for each match\n")

    if not typer.confirm("Continue?"):
        raise typer.Abort()

    async def run():
        async with Orchestrator() as orch:
            result = await orch.run_full_pipeline()

            console.print("\n[bold green]Pipeline Complete![/bold green]\n")

            table = Table(title="Summary")
            table.add_column("Metric")
            table.add_column("Value")

            if "final_stats" in result:
                stats = result["final_stats"]
                table.add_row("Total Teams", str(stats.get("total_teams", 0)))
                table.add_row("Total Matches", str(stats.get("total_matches", 0)))
                table.add_row(
                    "Matches with Demo",
                    str(stats.get("matches_with_demo", 0)),
                )
                table.add_row("Total Events", str(stats.get("total_events", 0)))

            console.print(table)

    asyncio.run(run())


@app.command()
def stats():
    """Show current database statistics."""
    setup_logging()

    async def run():
        orch = Orchestrator()
        stats = await orch.db.get_stats()

        table = Table(title="Database Statistics")
        table.add_column("Metric")
        table.add_column("Value")

        for key, value in stats.items():
            table.add_row(key.replace("_", " ").title(), str(value))

        console.print(table)

    asyncio.run(run())


@app.command()
def export(
    output_dir: Path = typer.Option(
        Path("exports"),
        "--output",
        "-o",
        help="Output directory",
    ),
):
    """Export data to JSONL files."""
    setup_logging()

    async def run():
        async with Orchestrator() as orch:
            result = await orch.export_to_jsonl(output_dir)

            console.print(f"\n[green]✓[/green] Export complete to {output_dir}")
            for name, info in result.items():
                console.print(f"  {name}: {info['count']} records")

    asyncio.run(run())


@app.command()
def retry_failed():
    """Retry failed match scrapes."""
    setup_logging()

    async def run():
        orch = Orchestrator()
        failures = await orch.db.get_unresolved_failures()

        if not failures:
            console.print("[green]No failed matches to retry[/green]")
            return

        console.print(f"Found {len(failures)} failed matches")

        if not typer.confirm("Retry all?"):
            raise typer.Abort()

        async with Orchestrator() as orch:
            match_ids = [f["match_id"] for f in failures]
            result = await orch.scrape_match_details(match_ids)

            console.print(
                f"\n[green]✓[/green] Retried {result['matches_processed']} matches"
            )
            console.print(f"[green]✓[/green] Successfully scraped {result['matches_success']}")

    asyncio.run(run())


def main():
    """Main entry point."""
    app()


if __name__ == "__main__":
    main()
