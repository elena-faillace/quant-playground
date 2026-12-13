"""The dashboard: a small web app that shows what the collector is doing and what it stored.

It has no access to the data files. Everything comes from the data API (`api_data`) over HTTP, so it
runs the same on the laptop and on the NAS: only API_URL changes.

  app.py        the pages (/, /charts) and the page panels they load (/panels/...)
  templates/    the HTML, one file per page and one per panel
  static/       the stylesheet, the page script, and the two JavaScript libraries (HTMX, Plotly)
"""
