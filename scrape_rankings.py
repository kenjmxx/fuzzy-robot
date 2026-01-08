#!/usr/bin/env python3
"""Script to scrape HLTV rankings for 2025."""

import asyncio
import json
import re
import time
import random
from datetime import datetime, timedelta
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from supabase import create_client

# Config
SUPABASE_URL = "https://javdmmwusffeiucpmxwn.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImphdmRtbXd1c2ZmZWl1Y3BteHduIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc2Nzg4MTc4MywiZXhwIjoyMDgzNDU3NzgzfQ.-nnudpHkQ1H_gpgkJfhWeGh_hQiUL9S95lEB-XfGbiI"
FLARESOLVERR_URL = "http://localhost:8191/v1"

# Initialize Supabase
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


async def fetch_via_flaresolverr(url: str, timeout: int = 60000) -> str:
    """Fetch URL through FlareSolverr."""
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            FLARESOLVERR_URL,
            json={
                "cmd": "request.get",
                "url": url,
                "maxTimeout": timeout,
            },
        )
        data = response.json()

        if data.get("status") != "ok":
            raise Exception(f"FlareSolverr error: {data.get('message')}")

        return data.get("solution", {}).get("response", "")


def get_mondays_2025() -> list[datetime]:
    """Get all Monday dates for 2025."""
    mondays = []
    date = datetime(2025, 1, 1)

    # Find first Monday
    while date.weekday() != 0:
        date += timedelta(days=1)

    # Collect all Mondays
    while date.year == 2025:
        mondays.append(date)
        date += timedelta(days=7)

    return mondays


def build_ranking_url(date: datetime) -> str:
    """Build HLTV ranking URL for a specific date."""
    # Format: /ranking/teams/2025/january/6
    month = date.strftime("%B").lower()
    return f"https://www.hltv.org/ranking/teams/{date.year}/{month}/{date.day}"


def parse_ranking_page(html: str, week_date: datetime) -> tuple[list[dict], list[dict]]:
    """Parse ranking page and extract teams and rankings."""
    soup = BeautifulSoup(html, "lxml")

    teams = []
    rankings = []

    # Find ranked teams
    ranked_teams = soup.select(".ranked-team")

    for i, team_elem in enumerate(ranked_teams[:50], 1):
        try:
            # Get rank
            rank_elem = team_elem.select_one(".position")
            rank_text = rank_elem.get_text(strip=True) if rank_elem else str(i)
            rank = int(re.sub(r"[^\d]", "", rank_text) or i)

            # Get team link and info
            team_link = team_elem.select_one("a.moreLink")
            if not team_link:
                team_link = team_elem.select_one("a[href*='/team/']")

            if not team_link:
                print(f"  Warning: No team link found for rank {rank}")
                continue

            team_url = team_link.get("href", "")
            team_id_match = re.search(r"/team/(\d+)/", team_url)
            if not team_id_match:
                continue

            team_id = int(team_id_match.group(1))

            # Get team name
            name_elem = team_elem.select_one(".name")
            team_name = name_elem.get_text(strip=True) if name_elem else f"Team_{team_id}"

            teams.append({
                "team_id": team_id,
                "team_name": team_name,
                "hltv_url": f"https://www.hltv.org{team_url}",
                "scraped_at": datetime.utcnow().isoformat(),
            })

            rankings.append({
                "week_date": week_date.strftime("%Y-%m-%d"),
                "team_id": team_id,
                "team_rank": rank,
                "scraped_at": datetime.utcnow().isoformat(),
            })

        except Exception as e:
            print(f"  Error parsing team at position {i}: {e}")

    return teams, rankings


async def scrape_ranking_week(week_date: datetime) -> tuple[list[dict], list[dict]]:
    """Scrape rankings for a specific week."""
    url = build_ranking_url(week_date)
    print(f"Fetching {week_date.strftime('%Y-%m-%d')}: {url}")

    html = await fetch_via_flaresolverr(url)
    teams, rankings = parse_ranking_page(html, week_date)

    print(f"  Found {len(teams)} teams")
    return teams, rankings


def save_to_supabase(teams: list[dict], rankings: list[dict]):
    """Save teams and rankings to Supabase."""
    if teams:
        # Deduplicate teams by team_id
        unique_teams = {t["team_id"]: t for t in teams}
        supabase.table("teams").upsert(
            list(unique_teams.values()),
            on_conflict="team_id"
        ).execute()
        print(f"  Saved {len(unique_teams)} teams")

    if rankings:
        supabase.table("team_rankings").upsert(
            rankings,
            on_conflict="week_date,team_id"
        ).execute()
        print(f"  Saved {len(rankings)} rankings")


async def main():
    """Main function."""
    print("=" * 60)
    print("HLTV Rankings Scraper - 2025")
    print("=" * 60)

    mondays = get_mondays_2025()
    print(f"Found {len(mondays)} weeks to scrape")

    all_teams = {}
    all_rankings = []

    for i, monday in enumerate(mondays, 1):
        print(f"\n[{i}/{len(mondays)}] Week of {monday.strftime('%Y-%m-%d')}")

        try:
            teams, rankings = await scrape_ranking_week(monday)

            # Accumulate
            for team in teams:
                all_teams[team["team_id"]] = team
            all_rankings.extend(rankings)

            # Save periodically
            if i % 5 == 0 or i == len(mondays):
                save_to_supabase(list(all_teams.values()), all_rankings)
                all_rankings = []  # Reset after save

            # Rate limit
            delay = random.uniform(3, 6)
            print(f"  Waiting {delay:.1f}s...")
            await asyncio.sleep(delay)

        except Exception as e:
            print(f"  ERROR: {e}")
            continue

    # Final save
    if all_rankings:
        save_to_supabase(list(all_teams.values()), all_rankings)

    # Summary
    print("\n" + "=" * 60)
    print("DONE!")
    result = supabase.table("teams").select("team_id", count="exact").execute()
    print(f"Total teams in DB: {result.count}")
    result = supabase.table("team_rankings").select("id", count="exact").execute()
    print(f"Total rankings in DB: {result.count}")


if __name__ == "__main__":
    asyncio.run(main())
