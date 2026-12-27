# Website Extract

Capture a public webpage in Chromium and work with the resulting HTML offline. The [section pipeline](brand-style/pipeline/README.md) can also produce standalone components and editable source files. [Web Extract 2](web-extract-2/README.md) contains the original fidelity experiments.

```sh
cd brand-style
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
python pipeline/run.py --stage whole https://example.com/
```

Open `output/shared/example.com/page.html` in a disposable browser. This captures one page's frontend. It cannot recreate a backend or guarantee that all lazy states or animations were visited. Use public sites you have permission to process. Captured pages execute third-party code. Keep captures private and never enter credentials.
