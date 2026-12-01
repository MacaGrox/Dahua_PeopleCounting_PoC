import csv
import ssl
import time
from datetime import datetime, timedelta
from ftplib import FTP, FTP_TLS
from pathlib import Path
import requests
from requests.auth import HTTPDigestAuth

# Dahua camera & CGI settings, replaced with mosaict
DEVICE_IP = "10.220.190.81"
USERNAME = "mosaic"
PASSWORD = "mosaic"
CHANNEL = 1
BASE_URL = f"http://{DEVICE_IP}/cgi-bin/videoStatServer.cgi"

# CSV export settings
STORE_ID = "S004"
HEADER_CODE = 10
RECORD_CODE = 15
EXPORT_DIR = Path("exports")

# FTPS server settings
FTP_HOST = "127.0.0.1"
FTP_PORT = 21
FTP_USERNAME = "mosaic"
FTP_PASSWORD = "mosaic"
FTP_REMOTE_DIR = "/"


class ReusedSessionFTP_TLS(FTP_TLS):
    """Custom FTP_TLS subclass that reuses the control channel's SSL session for the data channel.
    Prevents FileZilla/enterprise FTPS servers from rejecting transfers with error 425 (MitM protection).
    """

    def ntransfercmd(self, cmd, rest=None):
        # Call base FTP.ntransfercmd directly to get the raw socket before FTP_TLS wraps it without a session
        conn, size = FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            # Manually inject the control channel's SSL session into the data channel socket
            conn = self.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=self.sock.session,
            )
        return conn, size


def upload_to_ftp(local_file: Path):
    """Upload the generated CSV file to the FTPS server over an encrypted data channel."""
    print(f"[FTPS] Uploading {local_file.name} to {FTP_HOST}:{FTP_PORT}...")

    try:
        context = ssl.create_default_context()
        # Pin to TLS 1.2 because TLS 1.3 post-handshake session tickets break session resumption in ftplib
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        # Accept self-signed certificates on local/internal PoC test environments
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

        with ReusedSessionFTP_TLS(context=context) as ftp:
            ftp.connect(FTP_HOST, FTP_PORT, timeout=30)
            ftp.login(FTP_USERNAME, FTP_PASSWORD)
            ftp.prot_p()  # Enable encrypted data channel (PROT P)
            ftp.set_pasv(True)  # Enable Passive Mode (PASV) for firewall traversal
            ftp.cwd(FTP_REMOTE_DIR)

            with local_file.open("rb") as f:
                # Trigger ntransfercmd and stream the CSV file in binary mode
                ftp.storbinary(f"STOR {local_file.name}", f)

        print("[FTPS] Upload successful.")
    except Exception as e:
        print(f"[FTPS] Upload failed: {e}")


def parse_key_value(text: str) -> dict:
    """Parse standard Dahua 'key=value' plain text response (from startFind) into a dictionary."""
    data = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()
    return data


def parse_info_list(text: str) -> list:
    """Parse indexed Dahua 'info[i].field=value' array response (from doFind) into a sorted list of dicts."""
    results = {}
    for line in text.splitlines():
        if "=" not in line or not line.strip().startswith("info["):
            continue
        try:
            key, val = [part.strip() for part in line.split("=", 1)]
            idx_end = key.index("]")
            idx = int(key[5:idx_end])
            field = key[idx_end + 2 :]
            results.setdefault(idx, {})[field] = val
        except (ValueError, IndexError):
            continue

    return [results[i] for i in sorted(results)]


def dahua_request(params: dict) -> str:
    """Send an authenticated GET request to the Dahua videoStatServer CGI endpoint."""
    response = requests.get(
        BASE_URL,
        params=params,
        auth=HTTPDigestAuth(USERNAME, PASSWORD),
        timeout=30,
    )
    response.raise_for_status()
    return response.text


def start_find(start_time: str, end_time: str) -> tuple[int, int]:
    """Initialize a people counting search session and return (token, totalCount)."""
    text = dahua_request(
        {
            "action": "startFind",
            "channel": CHANNEL,
            "condition.StartTime": start_time,
            "condition.EndTime": end_time,
            "condition.Granularity": "Hour",
            "condition.RuleType": "NumberStat",
        }
    )
    data = parse_key_value(text)
    return int(data["token"]), int(data["totalCount"])


def do_find(token: int, count: int) -> list:
    """Fetch the query results for an active search token."""
    if count == 0:
        return []

    text = dahua_request(
        {
            "action": "doFind",
            "channel": CHANNEL,
            "token": token,
            "beginNumber": 0,
            "count": count,
        }
    )
    return parse_info_list(text)


def stop_find(token: int):
    """Release the active search token on the camera."""
    dahua_request(
        {
            "action": "stopFind",
            "channel": CHANNEL,
            "token": token,
        }
    )


def export_csv(results: list, export_time: datetime) -> Path:
    """Format hourly counting records into the required 8-column semicolon-separated CSV."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    export_date = export_time.strftime("%Y%m%d")
    export_timestamp = export_time.strftime("%Y%m%d%H%M%S")
    output_path = EXPORT_DIR / f"{export_date}{STORE_ID}.csv"

    with output_path.open(mode="w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";", lineterminator="\r\n")

        for item in results:
            # Convert camera EndTime (YYYY-MM-DD HH:MM:SS) to DDMMYYYYHHMMSS
            end_str = item.get("EndTime", "")
            gen_timestamp = ""
            if end_str:
                try:
                    dt = datetime.strptime(end_str, "%Y-%m-%d %H:%M:%S")
                    gen_timestamp = dt.strftime("%d%m%Y%H%M%S")
                except ValueError:
                    pass

            row = [
                HEADER_CODE,  # Col A: Fixed 10
                f"{STORE_ID}{export_date}",  # Col B: StoreID + ExportDate
                export_timestamp,  # Col C: ExportDate + ExportTime
                STORE_ID,  # Col D: StoreID
                gen_timestamp,  # Col E: Generation timestamp
                RECORD_CODE,  # Col F: Fixed 15
                item.get("EnteredSubtotal", "0"),  # Col G: Visitor IN
                item.get("ExitedSubtotal", "0"),  # Col H: Visitor OUT
            ]
            writer.writerow(row)

    print(f"[CSV] Exported {len(results)} rows to {output_path}")
    return output_path


def collect_last_24_hours(export_time: datetime | None = None):
    """Query the previous 24 hours of hourly people counting data, save as CSV, and upload via FTPS.
    If export_time is provided (e.g., 00:00:00 from the scheduler), it queries [export_time - 24h, export_time].
    """
    if export_time is None:
        export_time = datetime.now()

    start_str = (export_time - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    end_str = export_time.strftime("%Y-%m-%d %H:%M:%S")

    print(f"[Dahua] Querying range: {start_str} -> {end_str}")

    token = None

    try:
        token, total_count = start_find(start_str, end_str)
        print(f"[Dahua] Session token={token}, total records={total_count}")

        # Guard against generating/uploading empty 0-row CSV files when no records exist
        if total_count > 0:
            results = do_find(token, total_count)
            for r in results:
                print(
                    f"  {r.get('StartTime')} -> {r.get('EndTime')} | "
                    f"In: {r.get('EnteredSubtotal', 0)}, Out: {r.get('ExitedSubtotal', 0)}"
                )

            csv_file = export_csv(results, export_time)
            upload_to_ftp(csv_file)
        else:
            print(
                "[Dahua] No records returned (totalCount = 0). Skipped CSV export and FTPS upload."
            )

    except requests.RequestException as e:
        print(f"[Dahua] HTTP request error: {e}")
    except Exception as e:
        print(f"[Dahua] Unexpected error: {e}")
    finally:
        # Always close the search session on the camera to avoid leaking tokens
        if token is not None:
            try:
                stop_find(token)
            except requests.RequestException as e:
                print(f"[Dahua] Failed to close search token {token}: {e}")


def wait_until_midnight():
    """Run the export automatically every day at 00:00:00."""
    try:
        while True:
            now = datetime.now()
            next_midnight = now.replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            ) + timedelta(days=1)

            seconds_until_midnight = (next_midnight - now).total_seconds()

            print(
                f"\n[Scheduler] Current time: {now:%Y-%m-%d %H:%M:%S} | "
                f"Next run: {next_midnight:%Y-%m-%d %H:%M:%S} "
                f"(sleeping {seconds_until_midnight / 3600:.2f} hours)"
            )

            time.sleep(seconds_until_midnight)

            print(
                f"[Scheduler] Triggering scheduled export at {next_midnight:%Y-%m-%d %H:%M:%S}..."
            )
            collect_last_24_hours(export_time=next_midnight)
    except KeyboardInterrupt:
        print("\n[Scheduler] Stopped manually by user.")


if __name__ == "__main__":
    wait_until_midnight()
