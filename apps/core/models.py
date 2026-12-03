"""Persistence for shared rate-limit buckets across worker processes."""

from django.db import models


class RateBucket(models.Model):
    """Store a hashed client/scope key and its current fixed-window counter."""

    key = models.CharField(max_length=64, primary_key=True)
    window = models.BigIntegerField(db_index=True)
    count = models.PositiveIntegerField(default=0)
