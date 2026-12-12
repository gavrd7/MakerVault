from django.db import models


class MailConfiguration(models.Model):
    # One instance-wide override. No credentials are copied from the environment.
    encrypted = models.TextField()
