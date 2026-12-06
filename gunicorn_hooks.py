'''
keep macos from screen locking while gunicorn is running our server
'''

from wakepy import keep

class KeepContextGlobal:
    '''
    keep is a context manager; which is great
    except when you are using it with hook callbacks
    adapt it by stashing global instances
    '''
    @classmethod
    def start(cls):
        cls.instance = keep.presenting().__enter__()

    @classmethod
    def stop(cls):
        # assumes we are never in the exception bubble path
        cls.instance.__exit__(None, None, None)


def on_starting(_):
    KeepContextGlobal.start()

def on_exit(_):
    KeepContextGlobal.stop()
