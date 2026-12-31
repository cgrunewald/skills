# snapserve

Serves a folder over HTTP and saves a list of the requests.

```sh
python snapserve.py ./public --output requests.log
```

It listens on port 8080 unless you pass `--port`.
