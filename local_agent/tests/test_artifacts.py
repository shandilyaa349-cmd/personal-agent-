from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from local_agent.artifacts import create_artifact


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.identifier = uuid.uuid4().hex

    def tearDown(self):
        self.temp.cleanup()

    def test_document_real_ooxml(self):
        output = create_artifact(self.root, self.identifier, 'document', '<Client> & Report', 'पहली line\nSecond <line>\twith tab')
        self.assertEqual(output['path'].name, self.identifier + '.docx')
        self.assertEqual(output['size'], output['path'].stat().st_size)
        self.assertTrue(output['mime_type'].endswith('wordprocessingml.document'))
        with ZipFile(output['path']) as file:
            self.assertIsNone(file.testzip())
            for name in ('[Content_Types].xml', '_rels/.rels', 'word/document.xml'):
                ET.fromstring(file.read(name))
            root = ET.fromstring(file.read('word/document.xml'))
            ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            texts = [node.text for node in root.findall('.//w:t', ns)]
            self.assertEqual(texts, ['<Client> & Report', 'पहली line', 'Second <line>', 'with tab'])
            self.assertIsNotNone(root.find('.//w:tab', ns))

    def test_email_real_mime_draft(self):
        output = create_artifact(self.root, self.identifier, 'email_draft', 'नमस्ते client', 'Hello team\nPlease review.')
        draft = BytesParser(policy=policy.default).parsebytes(output['path'].read_bytes())
        self.assertEqual(draft['Subject'], 'नमस्ते client')
        self.assertEqual(draft['X-Unsent'], '1')
        self.assertIsNone(draft['To'])
        self.assertIsNone(draft['From'])
        self.assertEqual(draft.get_content_type(), 'text/plain')
        self.assertEqual(draft.get_content().replace('\r\n', '\n'), 'Hello team\nPlease review.\n')
        self.assertEqual(output['mime_type'], 'message/rfc822')

    def test_reject_validation(self):
        for artifact_id, kind, title, body in [
            ('../outside', 'document', 'title', 'text'),
            (self.identifier, 'pdf', 'title', 'text'),
            (self.identifier, 'email_draft', 'Subject\r\nBcc: victim@example.com', 'text'),
            (self.identifier, 'document', 'title', 'control\x00'),
            (self.identifier, 'document', 'title', '\ud800'),
            (self.identifier, 'document', '', 'text'),
            (self.identifier, 'document', 'title', '   '),
        ]:
            with self.subTest(artifact_id=artifact_id, kind=kind, title=title):
                with self.assertRaises(ValueError):
                    create_artifact(self.root, artifact_id, kind, title, body)
        self.assertFalse((self.root / 'artifacts').exists())

    def test_idempotency_and_no_overwrite_for_both(self):
        for kind in ['document', 'email_draft']:
            first = create_artifact(self.root, self.identifier, kind, 'title', 'text')
            data = first['path'].read_bytes()
            second = create_artifact(self.root, self.identifier, kind, 'title', 'text')
            self.assertEqual(first, second)
            with self.assertRaises(ValueError):
                create_artifact(self.root, self.identifier, kind, 'title', 'modified text')
            self.assertEqual(first['path'].read_bytes(), data)
            self.assertEqual(list(self.root.glob('artifacts/.artifact-*')), [])

    def test_reject_nonregular_file_without_blocking(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO unsupported')
        folder = self.root / 'artifacts'
        folder.mkdir()
        target = folder / (self.identifier + '.docx')
        os.mkfifo(target)
        with self.assertRaises(ValueError):
            create_artifact(self.root, self.identifier, 'document', 'title', 'text')

    def test_reject_symlink_target_and_parent(self):
        outside = self.root / 'outside'
        outside.mkdir()
        folder = self.root / 'artifacts'
        try:
            folder.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks are unavailable')
        with self.assertRaises(ValueError):
            create_artifact(self.root, self.identifier, 'document', 'title', 'text')
        folder.unlink()
        folder.mkdir()
        victim = outside / 'victim'
        victim.write_bytes(b'original')
        target = folder / (self.identifier + '.docx')
        target.symlink_to(victim)
        with self.assertRaises(ValueError):
            create_artifact(self.root, self.identifier, 'document', 'title', 'text')
        self.assertEqual(victim.read_bytes(), b'original')
        target.unlink()
        target.symlink_to(outside / 'nonexistent')
        with self.assertRaises(ValueError):
            create_artifact(self.root, self.identifier, 'document', 'title', 'text')
        self.assertFalse((outside / 'nonexistent').exists())


if __name__ == '__main__':
    unittest.main()
