import os
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler


class SortifyEventHandler(FileSystemEventHandler):

    def __init__(self, callback):
        self.callback = callback

    def on_created(self, event):
        if not event.is_directory:
            self.callback("created", event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self.callback("modified", event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self.callback("moved", {
                "src": event.src_path,
                "dest": event.dest_path
            })

    def on_deleted(self, event):
        if not event.is_directory:
            self.callback("deleted", event.src_path)


class FileWatcher:

    def __init__(self, callback):
        self.observer = Observer()
        self.callback = callback
        self.watches = {}

    def start_watching(self, path):
        if path in self.watches:
            return  # Already watching

        if not os.path.exists(path):
            return

        event_handler = SortifyEventHandler(self.callback)
        watch = self.observer.schedule(event_handler, path, recursive=True)
        self.watches[path] = watch

        if not self.observer.is_alive():
            self.observer.start()

        print(f"Started watching: {path}")

    def stop_watching(self, path=None):
        if path:
            if path in self.watches:
                self.observer.unschedule(self.watches[path])
                del self.watches[path]
                print(f"Stopped watching: {path}")
        else:
            self.observer.stop()
            self.observer.join()
            self.watches.clear()
            print("Stopped all watchers")
