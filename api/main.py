from http.server import BaseHTTPRequestHandler
import urllib.parse
import urllib.request
import csv
import io
import json
import os

# מפתח ה-API הפרטי ממשתני הסביבה של Vercel
API_SECRET_KEY = os.environ.get('API_SECRET_KEY', '')

# מזהה המאגר מתוך הכתובת ששלחת
HF_DATASET_ID = 'infinity-non-comercial/sandstormsearchdatabase'

def _huggingface_server(query, limit=100):
    headers = ['site_name', 'site_url', 'crawled_at', 'title', 'text', 'links', 'status']
    clean_query = str(query).strip()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)

    if not clean_query:
        return 0, output.getvalue()

    params = urllib.parse.urlencode({
        'dataset': HF_DATASET_ID,
        'config': 'default',
        'split': 'train',
        'query': clean_query,
        'offset': 0,
        'length': min(int(limit), 100)
    })
    
    # הכתובת הרשמית של מנוע החיפוש המובנה ב-Hugging Face
       hf_host = 'datasets-server.' + 'huggingface.co'
    search_url = f'https://{hf_host}/search?{params}'


    req = urllib.request.Request(search_url)
    req.add_header('User-Agent', 'Sandstorm-Search-API')
    req.add_header('Accept', 'application/json')

    with urllib.request.urlopen(req, timeout=15) as response:
        data = json.loads(response.read().decode('utf-8'))

    rows = data.get('rows', [])
    total_matches = data.get('num_rows_total', len(rows))

    for item in rows:
        row_data = item.get('row', {})
        writer.writerow([row_data.get(col, '') for col in headers])

    return total_matches, output.getvalue()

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
            total_results, csv_results = search_huggingface_server(query)
            self.send_json(200, {
                'status': 'success',
                'query': query,
                'nrofre': total_results,
                'results': csv_results,
            })
        except Exception as e:
            self.send_json(500, {'error': f'שגיאה בחיפוש מול Hugging Face: {str(e)}'})
