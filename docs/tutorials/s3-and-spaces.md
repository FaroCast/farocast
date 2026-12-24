# Keep the workspace in a bucket (S3, DigitalOcean Spaces, MinIO)

The workspace can live in an S3-compatible bucket instead of only on this computer. Farocast pulls the content and
images into a local copy, you work on that copy, and **Update live** writes a changed file back after showing you the
change. It is off until you turn it on.

Updating the stored copy of a published post does **not** change the post on the platform. Edit the live post on the
platform itself if it needs the change too.

This needs the Python package boto3 (`pip install boto3`). Without it Settings says so and nothing else changes.

## On the provider's site

- **AWS S3**: make a bucket, then an IAM user with a policy that allows `s3:ListBucket` on the bucket and
  `s3:GetObject` and `s3:PutObject` on its objects. Make an access key for that user.
- **DigitalOcean Spaces**: make a Space, then under API > Spaces Keys make a key pair. The endpoint is
  `https://<region>.digitaloceanspaces.com`, for example `https://ams3.digitaloceanspaces.com`.
- **MinIO**: make a bucket and an access key in the MinIO console. The endpoint is your server's address, for example
  `http://localhost:9000`.

Keep the keys limited to this one bucket.

## In Farocast

1. Settings > Keys: add `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` with the two values. Other names work too if you
   change `access_key_name` and `secret_key_name`.
2. Settings > Folder and storage > Remote storage: set `kind` to `s3`, fill `bucket`, `endpoint_url` (empty for AWS),
   `region` and, if the content sits in a folder of the bucket, `prefix`. Turn `enabled` on and Save.
3. Press **Check connection**. It lists a few of the bucket's files. Nothing is written.
4. Press **Pull content and images**. Files go to the local copy (`cache_dir`); files you changed locally are kept.
5. Press **Work on the pulled copy** to make that copy the workspace.
6. In the Project explorer each file then has **Save locally** and **Update live**. Update live shows the change and
   asks before it writes.

## Common errors

- **"A bucket needs the boto3 package"**: run `pip install boto3` in the environment that runs Studio (`.venv/bin/python -m pip install boto3` in a standard install), then restart it with `./farocast restart`.
- **AccessDenied**: the key lacks one of the three permissions, or belongs to another bucket.
- **"The remote copy changed after you looked at it"**: someone else wrote the file in the meantime. Pull again, then
  make your change.
- **SignatureDoesNotMatch**: the secret was pasted with a space, or the region does not match the endpoint.
- **Could not connect**: check `endpoint_url`; Spaces needs `https://` and the region in the address.
