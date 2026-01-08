#!/usr/bin/env python3
"""Script to scrape match results for Top-50 teams from 2025."""

import asyncio
import json
import re
import random
from datetime import datetime, timezone
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from supabase import create_client

# Config
SUPABASE_URL = "https://javdmmwusffeiucpmxwn.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImphdmRtbXd1c2ZmZWl1Y3BteHduIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc2Nzg4MTc4MywiZXhwIjoyMDgzNDU3NzgzfQ.-nnudpHkQ1H_gpgkJfhWeGh_hQiUL9S95lEB-XfGbiI"
FLARESOLVERR_URL = "http://localhost:8191/v1"
TARGET_YEAR = 2025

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


def build_results_url(team_id: int, offset: int = 0) -> str:
    """Build URL for team results page."""
    base = f"https://www.hltv.org/results?team={team_id}"
    base += f"&startDate={TARGET_YEAR}-01-01&endDate={TARGET_YEAR}-12-31"
    if offset > 0:
        base += f"&offset={offset}"
    return base


def parse_date_from_headline(headline_text: str) -> Optional[datetime]:
    """Parse date from headline like 'Results for December 13th 2025'."""
    import calendar

    # Remove "Results for " prefix
    text = re.sub(r"Results\s+for\s+", "", headline_text, flags=re.IGNORECASE)
    # Remove ordinal suffixes
    text = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", text)

    # Try parsing
    formats = ["%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"]
    for fmt in formats:
        try:
            return datetime.strptime(text.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def parse_results_page(html: str, team_id: int) -> tuple[list[dict], bool, Optional[int]]:
    """
    Parse results page.

    Returns:
        - List of match info dicts
        - Has more pages
        - Next offset
    """
    soup = BeautifulSoup(html, "lxml")
    matches = []

    # Find main results container
    results_holder = soup.select_one(".results-holder")
    if not results_holder:
        print(f"    Warning: No results-holder found")
        return [], False, None

    # Parse by date groups (results-sublist)
    sublists = results_holder.select(".results-sublist")

    for sublist in sublists:
        # Get date from headline
        headline = sublist.select_one(".standard-headline")
        current_date = None
        if headline:
            current_date = parse_date_from_headline(headline.get_text(strip=True))

        # Parse result items in this group
        result_cons = sublist.select(".result-con")
        for item in result_cons:
            try:
                match_info = parse_result_item(item, current_date)
                if match_info:
                    matches.append(match_info)
            except Exception as e:
                print(f"    Error parsing result: {e}")

    # Check pagination
    has_next = False
    next_offset = None

    pagination = soup.select_one(".pagination-nav")
    if pagination:
        next_links = pagination.select('a[href*="offset="]')
        for link in next_links:
            href = link.get("href", "")
            match = re.search(r"offset=(\d+)", href)
            if match:
                offset_val = int(match.group(1))
                if offset_val > 0:
                    has_next = True
                    next_offset = offset_val

    return matches, has_next, next_offset


def parse_result_item(item, current_date: Optional[datetime] = None) -> Optional[dict]:
    """Parse a single result item."""
    # Get match link
    match_link = item.select_one("a.a-reset")
    if not match_link:
        return None

    match_url = match_link.get("href", "")
    match_id_match = re.search(r"/matches/(\d+)/", match_url)
    if not match_id_match:
        return None

    match_id = int(match_id_match.group(1))

    # Get teams
    team_cells = item.select(".team-cell, .team")
    team1_id = None
    team2_id = None
    team1_name = ""
    team2_name = ""

    if len(team_cells) >= 2:
        for i, cell in enumerate(team_cells[:2]):
            team_link = cell.select_one("a[href*='/team/']")
            if team_link:
                team_url = team_link.get("href", "")
                team_id_match = re.search(r"/team/(\d+)/", team_url)
                if team_id_match:
                    if i == 0:
                        team1_id = int(team_id_match.group(1))
                        team1_name = team_link.get_text(strip=True)
                    else:
                        team2_id = int(team_id_match.group(1))
                        team2_name = team_link.get_text(strip=True)

    # Get score
    score_elem = item.select_one(".result-score")
    team1_score = 0
    team2_score = 0
    if score_elem:
        score_text = score_elem.get_text(strip=True)
        scores = re.findall(r"\d+", score_text)
        if len(scores) >= 2:
            team1_score = int(scores[0])
            team2_score = int(scores[1])

    # Use the date from parent group (passed in)
    match_date = current_date

    # Get event
    event_link = item.select_one("a[href*='/events/']")
    event_id = None
    event_name = ""
    if event_link:
        event_url = event_link.get("href", "")
        event_id_match = re.search(r"/events/(\d+)/", event_url)
        if event_id_match:
            event_id = int(event_id_match.group(1))
        event_name = event_link.get_text(strip=True)

    return {
        "match_id": match_id,
        "date": match_date.isoformat() if match_date else None,
        "team1_id": team1_id,
        "team2_id": team2_id,
        "team1_name": team1_name,
        "team2_name": team2_name,
        "team1_score": team1_score,
        "team2_score": team2_score,
        "event_id": event_id,
        "event_name": event_name,
        "match_url": f"https://www.hltv.org{match_url}",
    }


async def scrape_team_results(team_id: int, team_name: str) -> list[dict]:
    """Scrape all results for a team."""
    all_matches = []
    offset = 0
    page = 1

    print(f"  Scraping {team_name} (ID: {team_id})")

    while True:
        url = build_results_url(team_id, offset)
        print(f"    Page {page}, offset {offset}...")

        try:
            html = await fetch_via_flaresolverr(url)
            matches, has_next, next_offset = parse_results_page(html, team_id)

            all_matches.extend(matches)
            print(f"    Found {len(matches)} matches (total: {len(all_matches)})")

            if not has_next or not next_offset:
                break

            offset = next_offset
            page += 1

            # Rate limit
            await asyncio.sleep(random.uniform(2, 4))

        except Exception as e:
            print(f"    ERROR on page {page}: {e}")
            break

    return all_matches


def save_matches_to_supabase(matches: list[dict]):
    """Save matches to Supabase."""
    if not matches:
        return

    # Prepare records - filter out matches without date
    records = []
    for m in matches:
        if not m.get("date"):
            continue  # Skip matches without date
        records.append({
            "match_id": m["match_id"],
            "date": m["date"],
            "team1_id": m["team1_id"],
            "team2_id": m["team2_id"],
            "team1_score": m["team1_score"],
            "team2_score": m["team2_score"],
            "event_id": m["event_id"],
            "scraped_at": datetime.now(timezone.utc).isoformat(),
        })

    if not records:
        print(f"  No valid records to save (all had null dates)")
        return

    # Upsert in batches
    batch_size = 100
    saved = 0
    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        try:
            supabase.table("matches").upsert(batch, on_conflict="match_id").execute()
            saved += len(batch)
        except Exception as e:
            print(f"  DB error: {e}")

    print(f"  Saved {saved} matches to DB")


def save_events_to_supabase(matches: list[dict]):
    """Extract and save events from matches."""
    events = {}
    for m in matches:
        if m.get("event_id") and m.get("event_name"):
            events[m["event_id"]] = {
                "event_id": m["event_id"],
                "event_name": m["event_name"],
            }

    if events:
        try:
            supabase.table("events").upsert(
                list(events.values()),
                on_conflict="event_id"
            ).execute()
        except Exception as e:
            print(f"  Events DB error: {e}")


async def main():
    """Main function."""
    print("=" * 60)
    print("HLTV Results Scraper - 2025")
    print("=" * 60)

    # Get all teams from DB
    result = supabase.table("teams").select("team_id, team_name").execute()
    teams = result.data

    if not teams:
        print("No teams found in DB. Run rankings scraper first!")
        return

    print(f"Found {len(teams)} teams to scrape")

    all_matches = []

    for i, team in enumerate(teams, 1):
        team_id = team["team_id"]
        team_name = team["team_name"]

        print(f"\n[{i}/{len(teams)}] {team_name}")

        try:
            matches = await scrape_team_results(team_id, team_name)
            all_matches.extend(matches)

            # Save periodically
            if i % 5 == 0:
                # Deduplicate by match_id
                unique = {m["match_id"]: m for m in all_matches}
                save_matches_to_supabase(list(unique.values()))
                save_events_to_supabase(list(unique.values()))
                print(f"  Saved {len(unique)} unique matches so far")
                all_matches = []

            # Rate limit between teams
            await asyncio.sleep(random.uniform(3, 5))

        except Exception as e:
            print(f"  ERROR: {e}")
            continue

    # Final save
    if all_matches:
        unique = {m["match_id"]: m for m in all_matches}
        save_matches_to_supabase(list(unique.values()))
        save_events_to_supabase(list(unique.values()))

    # Summary
    print("\n" + "=" * 60)
    print("DONE!")
    result = supabase.table("matches").select("match_id", count="exact").execute()
    print(f"Total matches in DB: {result.count}")
    result = supabase.table("events").select("event_id", count="exact").execute()
    print(f"Total events in DB: {result.count}")


if __name__ == "__main__":
    asyncio.run(main())
