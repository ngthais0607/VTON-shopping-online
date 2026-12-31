"""Bodies are refused by size before they are parsed, so before sign-in is checked."""

MB = 1024 * 1024
TOO_LARGE = {
    "code": "request_too_large",
    "message": "Request body must not exceed 6 MB",
    "details": None,
}


def test_oversized_upload_is_refused_with_an_error_the_browser_can_read(client):
    response = client.post(
        "/api/v1/products/1/images",
        files={"file": ("photo.png", b"x" * (7 * MB), "image/png")},
        headers={"Origin": "http://localhost:3000", "X-Request-ID": "trace-large-1"},
    )

    assert response.status_code == 413
    assert response.json() == TOO_LARGE
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["x-request-id"] == "trace-large-1"


def test_oversized_body_without_a_declared_length_is_refused(client):
    chunks = (b"x" * MB for _ in range(7))

    response = client.post(
        "/api/v1/users/login",
        content=chunks,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json() == TOO_LARGE


def test_largest_allowed_image_still_reaches_the_endpoint(client):
    response = client.post(
        "/api/v1/products/1/images",
        files={"file": ("photo.png", b"x" * (5 * MB), "image/png")},
    )

    # Not signed in: the endpoint answers, not the size limit.
    assert response.status_code == 401
