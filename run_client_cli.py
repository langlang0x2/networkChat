"""Top-level entrypoint to start the CLI chat client.

Usage:
  python run_client_cli.py -s 127.0.0.1 -p 9999 -u alice
"""

from client.cli import main


if __name__ == "__main__":
    main()
