"""Masked PNG files beside the originals. Only checked pictures arrive here, never source bytes."""
import hashlib
import re

from app.core.material_originals import OriginalFiles


class ProtectedImages(OriginalFiles):
    """Reuse the original store's exclusive writes and its link, inode and digest checks for pictures."""
    label = '마스킹 이미지 파일'

    def __init__(self, db_path):
        super().__init__(db_path)
        self.root /= 'protected'

    def folder(self, project, material):
        if not re.fullmatch('[a-f0-9]{32}', material):
            raise ValueError('마스킹 이미지 정보가 손상되었습니다.')
        return self.check_path(self.root/hashlib.sha256(project.encode()).hexdigest()/material)

    def path(self, project, asset):
        if not re.fullmatch('[a-f0-9]{32}', asset['id']):
            raise ValueError('마스킹 이미지 정보가 손상되었습니다.')
        return self.check_path(self.folder(project, asset['material'])/(asset['id']+'.png'))

    def delete_all(self, project, material):
        with self.lock:
            folder = self.folder(project, material)
            if folder.is_dir():
                for path in [self.check_path(path) for path in folder.iterdir()]:
                    path.unlink()
                folder.rmdir()
