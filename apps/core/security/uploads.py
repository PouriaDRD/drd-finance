"""Limit actual multipart file bytes before Django's storage handlers receive them."""

from django.core.files.uploadhandler import FileUploadHandler, StopUpload

from .spreadsheet import MAX_BYTES


class BoundedUploadHandler(FileUploadHandler):
    """One file per request; reject declared or actual size above the application limit."""

    def __init__(self, request=None):
        super().__init__(request)
        self.total = 0
        self.files = 0

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self.files += 1
        if self.files > 1 or (self.content_length is not None and self.content_length > MAX_BYTES):
            self.request.drd_upload_rejected = True
            raise StopUpload(connection_reset=False)

    def receive_data_chunk(self, raw_data, start):
        self.total += len(raw_data)
        if self.total > MAX_BYTES:
            self.request.drd_upload_rejected = True
            raise StopUpload(connection_reset=False)
        return raw_data

    def file_complete(self, file_size):
        return None
