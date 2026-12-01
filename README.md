# Dahua Retail People Counting PoC

Python Proof of Concept (PoC) middleware developed during a Technical Informatics (*Technische Informatica*) internship at **Dahua Europe B.V.** (Zoetermeer, the Netherlands).  
This pipeline automates 24-hour hourly foot-traffic extraction from a Dahua dual-lens stereo vision camera (`IPC-HDW8441X-3D`) via the HTTP CGI API, transforms the raw output into a standardized 8-column ERP CSV format, and delivers it over an encrypted FTPS channel with TLS 1.2 session resumption.

---

## Key Features

- **Stateful HTTP Digest CGI Integration**: Queries `videoStatServer.cgi` using the 3-step lifecycle (`startFind` -> `doFind` -> `stopFind`), with session token cleanup enforced inside a `finally` block.
- **8-Column ERP CSV Transformation**: Parses indexed `info[i]` responses into semicolon-separated (`;`), UTF-8 with BOM (`utf-8-sig`), CRLF (`\r\n`) files (`exports/YYYYMMDDStoreID.csv`) with compact `DDMMYYYYHHMMSS` timestamps.
- **Enterprise FTPS Hardening**: Includes a custom `ReusedSessionFTP_TLS` subclass that injects the control channel's SSL session into the passive (`PASV`) data channel under `PROT P` and pins `TLS 1.2`, resolving FileZilla / enterprise FTPS `425 TLS session of data connection not resumed` rejections.
- **Zero-Row Upload Guard**: Skips CSV generation and FTPS transfer when `totalCount == 0` or network errors occur, preventing silent empty-file ingestion in downstream ERP/BI platforms.
- **Two Deployment Variants**:
  - `Peoplecount_SingleRun.py` — single-shot execution designed for Windows Task Scheduler or Linux Cron.
  - `Peoplecount_Midnight_Count.py` — standalone daemon with an integrated `wait_until_midnight()` (`00:00:00`) loop.

---

## Repository Structure

```text
Dahua_PeopleCounting_PoC/
├── Code/
│   ├── Peoplecount_SingleRun.py
│   └── Peoplecount_Midnight_Count.py
├── Documentation/
│   ├── AppendixA_PeopleCounting_Requirements_HaiLamLuo_1091181.xlsx
│   ├── AppendixB_PeopleCounting_Productbacklog_DoD_HaiLamLuo_1091181.xlsx
│   ├── AppendixC_PeopleCounting_Flowchart_HaiLamLuo_1091181.pdf
│   ├── AppendixD_PeopleCounting_TestReport_RobustnessAnalysis_HaiLamLuo_1091181.docx
│   ├── AppendixE_PeopleCounting_RiskAnalysis_HaiLamLuo_1091181.docx
│   └── AppendixK_Technical_Handover_Manual_HaiLamLuo_1091181.docx
└── README.md
```


Prerequisites & Installation
Python: 3.10 or higher (validated on Python 3.14)

External Dependencies: requests (all other modules are part of the Python Standard Library)
Hardware / Edge Rule: Dahua IPC-HDW8441X-3D configured with RuleType=NumberStat (Granularity=Hour) on Channel 1.

Bashpython -m venv .venv
.venv\Scripts\activate      # Windows
pip install requests
ConfigurationUpdate the configuration constants at the top of Peoplecount_SingleRun.py or Peoplecount_Midnight_Count.py before running (placeholder credentials "mosaic" are used for security):VariableDescriptionDEVICE_IPStatic IP address of the Dahua people-counting cameraUSERNAME / PASSWORDCamera HTTP Digest Authentication credentialsCHANNELCamera channel running the NumberStat rule (default: 1)STORE_IDStore identifier embedded in filename and CSV Columns B & D (e.g., "S004")HEADER_CODE / RECORD_CODEFixed ERP schema constants (10 / 15)EXPORT_DIRLocal output directory for generated CSV files (exports/)FTP_HOST / FTP_PORTTarget FTPS server host and port (default port: 21)FTP_USERNAME / FTP_PASSWORDFTPS account credentialsFTP_REMOTE_DIRDestination directory on the FTPS server (default: "/")
