"""Top-level entrypoint to start the chat server.

Usage:
  python run_server.py -H 0.0.0.0 -p 9999
"""

from server.main import main


if __name__ == "__main__":
    main()
