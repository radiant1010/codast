"""Masked PNG files beside the originals. Only checked pictures arrive here, never source bytes."""
import hashlib
import re

from app.core.material_originals import OriginalFiles


class ProtectedImages(OriginalFiles):
    """Reuse the original store's exclusive writes and its link, inode and digest checks for pictures."""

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

    def read(self, project, asset):
        try:
            return super().read(project, asset)
        except FileNotFoundError:
            raise FileNotFoundError('마스킹 이미지를 찾을 수 없습니다. 자료를 다시 첨부하세요.') from None
        except PermissionError:
            raise PermissionError('마스킹 이미지에 링크 또는 변경된 경로를 사용할 수 없습니다.') from None
        except ValueError:
            raise ValueError('마스킹 이미지가 변경되거나 손상되었습니다. 자료를 다시 첨부하세요.') from None

    def delete_all(self, project, material):
        with self.lock:
            folder = self.folder(project, material)
            if folder.is_dir():
                for path in [self.check_path(path) for path in folder.iterdir()]:
                    path.unlink()
                folder.rmdir()
