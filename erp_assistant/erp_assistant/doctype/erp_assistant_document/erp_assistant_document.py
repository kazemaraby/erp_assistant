from frappe.model.document import Document
from frappe.utils import strip_html_tags


class ERPAssistantDocument(Document):
    def before_save(self):
        # Text Editor stores HTML; keep a clean text version for chunking.
        if self.content:
            self.content = strip_html_tags(self.content).strip()
