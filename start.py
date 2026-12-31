"""Start the local harness with the project's standard single-process settings."""
import uvicorn


if __name__ == '__main__':
    from app.core.material_image_guard import install_model
    install_model()  # Setup only: skipped once verified, and a failed download never stops the server.
    uvicorn.run('app.main:create_app', factory=True, host='127.0.0.1', port=8765)
