"""Compatibility entry point; the standalone supervisor owns the controller."""

def start():
    import deploy
    deploy.start()
