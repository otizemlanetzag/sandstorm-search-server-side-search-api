from http.server import BaseHTTPRequestHandler
import urllib.parse
import urllib.request
import csv
import gzip
import io
import json
import os
import sys

try:
    csv.field_size_limit(sys.maxsize)
except OverflowError:
    csv.field_size_limit(2147483647)

# מפתח ה-API ממשתני הסביבה של Vercel
API_SECRET_KEY = os.environ.get('API_SECRET_KEY', '')

# מזהה המאגר בלבד (ללא https://huggingface.co)
HF_DATASET_ID = 'infinity-non-comercial/sandstormsearchdatabase'

def get_dataset_files():
    meta_url = f'https://huggingface.co{HF_DATASET_ID}'
    req = urllib.request.Request(meta_url)
    req.add_header('User-Agent', 'Vercel-HF-Search-API')
    with urllib.request.urlopen(req, timeout=15) as response:
        metadata = json.loads(response.read().decode('utf-8'))

    return [
        item['rfilename'] for item in metadata.get('siblings', [])
        if isinstance(item.get('rfilename'), str)
        and item['rfilename'].lower().endswith(('.csv', '.csv.gz'))
    ]

def search_data(query):
    headers = ['site_name', 'site_url', 'crawled_at', 'title', 'text', 'links', 'status']
    query_lower = str(query).strip().lower()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)

    if not query_lower:
        return 0, output.getvalue()

    data_paths = get_dataset_files()
    count = 0

    for file_path in data_paths:
        encoded_path = '/'.join(urllib.parse.quote(p) for p in file_path.split('/'))
        raw_url = f'https://huggingface.co/datasets/{HF_DATASET_ID}/resolve/main/{encoded_path}'

        req = urllib.request.Request(raw_url)
        req.add_header('User-Agent', 'Vercel-HF-Search-API')

        with urllib.request.urlopen(req, timeout=30) as response:
            # קריאה בזרימה (Streaming) כדי לא לפוצץ את ה-RAM של Vercel (444MB)
            stream = gzip.GzipFile(fileobj=response) if file_path.lower().endswith('.gz') else response
            text_stream = io.TextIOWrapper(stream, encoding='utf-8-sig', errors='replace', newline='')

            reader = csv.reader(text_stream)
            file_headers = next(reader, None)
            if not file_headers:
                continue

            clean_headers = [h.strip() for h in file_headers]

            for row in reader:
                if not any(query_lower in str(cell).lower() for cell in row):
                    continue

                row_dict = dict(zip(clean_headers, row))
                searchable = (
                    f"{row_dict.get('site_name', '')} "
                    f"{row_dict.get('site_url', '')} "
                    f"{row_dict.get('title', '')} "
                    f"{row_dict.get('text', '')}"
                ).lower()

                if query_lower in searchable:
                    count += 1
                    writer.writerow([row_dict.get(col, '') for col in headers])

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

        if not API_SECRET_KEY or user_key != API_SECRET_KEY:
            self.send_json(401, {'error': 'גישה נדחתה: מפתח API שגוי או חסר'})
            return

        if not query.strip():
            self.send_json(400, {'error': 'חסר פרמטר חיפוש (q)'})
            return

        try:
            total_results, csv_results = search_data(query)
            self.send_json(200, {
                'status': 'success',
                'query': query,
                'nrofre': total_results,
                'results': csv_results,
            })
        except Exception as e:
            self.send_json(500, {'error': f'שגיאה במשיכת הנתונים מ-Hugging Face: {str(e)}'})
