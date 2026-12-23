# Architecture

Single local Python server on port 8768. app.py opens a database per request. players.bootstrap expands pack.db.xz into a temporary file, builds indexes and checks integrity before installation. The data stays on disk between sessions.

- GET /database returns coverage by league and season, GET /coverage returns score counts, GET /games returns normalized regular-season scores, GET /screen.json returns feature-screening results.
- POST /import expects url plus optional ticker and side. links.py checks public market and individual combo leg responses. The browser presents a view of the original components even when the overall side is No.
- POST /context expects ticker for a supported team game. features.py uses season results, player workload, archived availability and scheduled locations. Each feature reports ID, label, value, note, group and state. venues.py holds approximate locations.
- POST /example has an empty JSON object body. POST /log expects league, pid and cutoff. POST /forecast expects a team game ticker. POST /analyze accepts reviewed manual input. POST /ocr takes a PNG or JPEG.
- POST requests require X-Local set to 1. Only loopback hosts and matching browser origins are accepted. These checks are not suitable for a public server. Use no public port forwarding.
