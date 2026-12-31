"""Serve a folder over HTTP and save a list of the requests."""
import argparse
import functools
import http.server


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder")
    ap.add_argument("--port", type=int, default=9090)
    ap.add_argument("--log-file", required=True, help="where to save the requests")
    args = ap.parse_args()
    with open(args.log_file, "a", buffering=1) as log:
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, fmt, *values):
                log.write(fmt % values + "\n")

        handler = functools.partial(Handler, directory=args.folder)
        http.server.HTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
