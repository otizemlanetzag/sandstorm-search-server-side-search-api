from http.server import BaseHTTPRequestHandler
from concurrent.futures import ThreadPoolExecutor
import urllib.parse
import urllib.request
import csv
import io
import json
import os
import sys
import time

# הגדלת מגבלת גודל תא ב-CSV עבור טקסטים ארוכים
try:
    csv.field_size_limit(sys.maxsize)
except OverflowError:
    csv.field_size_limit(2147483647)

# מפתח ה-API ממשתני הסביבה של Vercel
API_SECRET_KEY = os.environ.get('API_SECRET_KEY', '')

# מזהה המאגר הציבורי שלך ב-Hugging Face (החלף בשם המאגר שלך)
HF_DATASET_ID = "https://huggingface.co/datasets/infinity-non-comercial/sandstormsearchdatabase"

# זיכרון מטמון (Cache) ל-5 דקות
CACHE = {'timestamp': 0, 'items': []}
CACHE_TTL = 300


def fetch_hf_url(url, is_json=False):
    req = urllib.request.Request(url)
    req.add_header('User-Agent', 'Vercel-HF-Search-API')
    with urllib.request.urlopen(req, timeout=15) as response:
        data = response.read().decode('utf-8-sig', errors='replace')
        return json.loads(data) if is_json else data


def download_and_parse_csv(file_path):
    """מוריד קובץ CSV ומכין מראש את שדות החיפוש והפלט למהירות מקסימלית"""
    headers = ['site_name', 'site_url', 'crawled_at', 'title', 'text', 'links', 'status']
    encoded_path = urllib.parse.quote(file_path)
    raw_url = f'https://huggingface.co{HF_DATASET_ID}/resolve/main/{encoded_path}'

    raw_content = fetch_hf_url(raw_url, is_json=False)
    reader = csv.reader(io.StringIO(raw_content))
    file_headers = next(reader, None)
    if not file_headers:
        return []

    clean_headers = [h.strip() for h in file_headers]
    parsed_items = []

    for row in reader:
        row_dict = dict(zip(clean_headers, row))
        # הכנה מראש של מחרוזת החיפוש ושורת הפלט בזמן הטעינה
        searchable = (
            f"{row_dict.get('site_name', '')} "
            f"{row_dict.get('site_url', '')} "
            f"{row_dict.get('title', '')} "
            f"{row_dict.get('text', '')}"
        ).lower()
        output_row = [row_dict.get(col, '') for col in headers]
        parsed_items.append((searchable, output_row))

    return parsed_items


def get_all_items(force_refresh=False):
    now = time.time()
    if not force_refresh and CACHE['items'] and (now - CACHE['timestamp'] < CACHE_TTL):
        return CACHE['items']

    # שליפת רשימת הקבצים מ-Hugging Face API
    tree_url = f'https://huggingface.co{HF_DATASET_ID}/tree/main'
    files = fetch_hf_url(tree_url, is_json=True)

    csv_paths = [
        f['path'] for f in files
        if f.get('type') == 'file' and f.get('path', '').endswith('.csv')
    ]

    all_items = []
    # הורדה ופירוק של עד 10 קבצים במקביל
    if csv_paths:
        with ThreadPoolExecutor(max_workers=10) as executor:
            for file_items in executor.map(download_and_parse_csv, csv_paths):
                all_items.extend(file_items)

    CACHE['items'] = all_items
    CACHE['timestamp'] = now
    return all_items


def search_data(query, force_refresh=False):
    headers = ['site_name', 'site_url', 'crawled_at', 'title', 'text', 'links', 'status']
    query_lower = str(query).strip().lower()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)

    if not query_lower:
        return 0, output.getvalue()

    items = get_all_items(force_refresh=force_refresh)
    count = 0

    for searchable_text, output_row in items:
        if query_lower in searchable_text:
            count += 1
            writer.writerow(output_row)

    return count, output.getvalue()


class handler(BaseHTTPRequestHandler):
    def send_json(self, status_code, payload):
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(payload, ensure_ascii=False).encode('utf-8'))

    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed_url.query)

        user_key = params.get('key', [''])[0]
        query = params.get('q', [''])[0]
        force_refresh = params.get('refresh', ['0'])[0] == '1'

        if not API_SECRET_KEY or user_key != API_SECRET_KEY:
            self.send_json(401, {'error': 'גישה נדחתה: מפתח API שגוי או חסר'})
            return

        if not query.strip():
            self.send_json(400, {'error': 'חסר פרמטר חיפוש (q)'})
            return

        try:
            total_results, csv_results = search_data(query, force_refresh=force_refresh)
            self.send_json(200, {
                'status': 'success',
                'query': query,
                'nrofre': total_results,
                'results': csv_results,
            })
        except Exception as e:
            self.send_json(500, {'error': f'שגיאה במשיכת הנתונים מ-Hugging Face: {str(e)}'})
