"""Operations catalog presentation; historical verification is not current integrity."""

from datetime import datetime, timezone


def backup_rows(backups, jobs):
    records = {}
    for job in jobs:
        result = job.get("result", {})
        bid = result.get("backup_id") or job.get("backup_id")
        if job.get("operation") == "verify" and bid and bid not in records:
            records[bid] = job
    output = []
    for backup in backups:
        row = dict(backup)
        record = records.get(row["backup_id"])
        row["verification"] = "Not in recent history"
        if record:
            row["verification"] = (
                "Verification recorded"
                if record.get("state") == "succeeded"
                else "Verification: " + record.get("state", "unknown")
            )
        row["modified_at"] = datetime.fromtimestamp(row["modified"], timezone.utc)
        output.append(row)
    return output
