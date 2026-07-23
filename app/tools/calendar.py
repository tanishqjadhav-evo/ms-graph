"""Calendar tools — requires Calendars.Read / Calendars.ReadWrite."""
from typing import Optional

from ..graph_client import graph


def register(mcp):
    @mcp.tool()
    async def list_calendar_events(
        start_datetime: str,
        end_datetime: str,
        top: int = 25,
    ) -> dict:
        """List the signed-in user's calendar events in a time window.

        Args:
            start_datetime: ISO 8601 start, e.g. "2026-07-22T00:00:00"
            end_datetime: ISO 8601 end, e.g. "2026-07-29T00:00:00"
            top: max number of events to return (default 25, max 100)
        """
        top = min(max(top, 1), 100)
        events = await graph.get_paginated(
            "/me/calendarView",
            params={
                "startDateTime": start_datetime,
                "endDateTime": end_datetime,
                "$orderby": "start/dateTime",
                "$top": min(top, 50),
            },
            max_items=top,
        )
        return {
            "count": len(events),
            "events": [
                {
                    "id": e.get("id"),
                    "subject": e.get("subject"),
                    "start": e.get("start"),
                    "end": e.get("end"),
                    "location": (e.get("location") or {}).get("displayName"),
                    "organizer": (e.get("organizer") or {}).get("emailAddress", {}).get("address"),
                    "attendees": [
                        a.get("emailAddress", {}).get("address") for a in e.get("attendees", [])
                    ],
                    "isOnlineMeeting": e.get("isOnlineMeeting"),
                    "onlineMeetingUrl": e.get("onlineMeetingUrl"),
                }
                for e in events
            ],
        }

    @mcp.tool()
    async def get_calendar_event(event_id: str) -> dict:
        """Get full details of one calendar event by its id."""
        return await graph.get(f"/me/events/{event_id}")

    @mcp.tool()
    async def create_calendar_event(
        subject: str,
        start_datetime: str,
        end_datetime: str,
        timezone: str = "UTC",
        body_html: str = "",
        location: str = "",
        attendee_emails: Optional[list[str]] = None,
        is_online_meeting: bool = False,
    ) -> dict:
        """Create a new calendar event for the signed-in user.

        Args:
            subject: event title
            start_datetime: ISO 8601, e.g. "2026-07-25T15:00:00"
            end_datetime: ISO 8601, e.g. "2026-07-25T15:30:00"
            timezone: IANA/Windows timezone name, e.g. "Asia/Kolkata"
            body_html: HTML body content
            location: free-text location name
            attendee_emails: list of attendee email addresses
            is_online_meeting: create a Teams meeting link for this event
        """
        payload = {
            "subject": subject,
            "start": {"dateTime": start_datetime, "timeZone": timezone},
            "end": {"dateTime": end_datetime, "timeZone": timezone},
            "body": {"contentType": "HTML", "content": body_html},
            "isOnlineMeeting": is_online_meeting,
        }
        if location:
            payload["location"] = {"displayName": location}
        if attendee_emails:
            payload["attendees"] = [
                {"emailAddress": {"address": email}, "type": "required"} for email in attendee_emails
            ]
        return await graph.post("/me/events", json_body=payload)

    @mcp.tool()
    async def update_calendar_event(
        event_id: str,
        subject: Optional[str] = None,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        timezone: str = "UTC",
        body_html: Optional[str] = None,
        location: Optional[str] = None,
    ) -> dict:
        """Update fields of an existing calendar event. Only pass the fields you want to change."""
        payload: dict = {}
        if subject is not None:
            payload["subject"] = subject
        if start_datetime is not None:
            payload["start"] = {"dateTime": start_datetime, "timeZone": timezone}
        if end_datetime is not None:
            payload["end"] = {"dateTime": end_datetime, "timeZone": timezone}
        if body_html is not None:
            payload["body"] = {"contentType": "HTML", "content": body_html}
        if location is not None:
            payload["location"] = {"displayName": location}
        return await graph.patch(f"/me/events/{event_id}", json_body=payload)

    @mcp.tool()
    async def delete_calendar_event(event_id: str) -> dict:
        """Delete (cancel) a calendar event by id."""
        await graph.delete(f"/me/events/{event_id}")
        return {"status": "deleted", "event_id": event_id}
