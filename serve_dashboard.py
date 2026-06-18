#!/usr/bin/env python3
"""
Simple dashboard server.
Run: python3 serve_dashboard.py
Then open: http://localhost:8080/dashboard.html
"""
import http.server
import socketserver
import os
from pathlib import Path

PORT = 8080
DIRECTORY = str(Path(__file__).parent)

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        super().end_headers()

print(f"Starting Kalshi Dashboard at http://localhost:{PORT}/dashboard.html")
print("Press Ctrl+C to stop.")

with socketserver.TCPServer(("", PORT), Handler) as httpd:
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard server.")