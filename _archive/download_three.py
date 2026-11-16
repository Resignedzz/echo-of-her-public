import urllib.request, ssl, json

ctx = ssl.create_default_context()

urls = [
    'https://registry.npmmirror.com/three/latest',
    'https://registry.npmjs.org/three/latest',
]

for url in urls:
    try:
        print(f'Trying {url}...')
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=15, context=ctx)
        data = json.loads(resp.read())
        ver = data.get('version', '?')
        print(f'Latest version: {ver}')
        
        # Now download the file
        dl_url = f'https://registry.npmmirror.com/three/{ver}/files/build/three.min.js'
        print(f'Downloading from {dl_url}...')
        urllib.request.urlretrieve(dl_url, 'three.min.js')
        import os
        size = os.path.getsize('three.min.js')
        print(f'Downloaded: {size} bytes')
        break
    except Exception as e:
        print(f'Failed: {e}')
