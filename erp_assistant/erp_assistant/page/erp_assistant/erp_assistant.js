frappe.pages['erp_assistant'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('ERP Assistant'),
		single_column: true,
	});

	new ERPAssistant(page);
};

class ERPAssistant {
	constructor(page) {
		this.page = page;
		this.history = []; // [{role, content}]
		this.busy = false;
		this.render();
	}

	render() {
		const body = $(this.page.main);
		body.html(`
			<div class="hra-wrap">
				<div class="hra-messages"></div>
				<div class="hra-inputbar">
					<textarea class="hra-input form-control" rows="1"
						placeholder="${__('Ask about invoices, orders, stock, accounts, HR, policy…')}"></textarea>
					<button class="btn btn-primary hra-send">${__('Send')}</button>
				</div>
			</div>
		`);

		this.$messages = body.find('.hra-messages');
		this.$input = body.find('.hra-input');
		this.$send = body.find('.hra-send');

		this.greet();

		this.$send.on('click', () => this.send());
		this.$input.on('keydown', (e) => {
			if (e.key === 'Enter' && !e.shiftKey) {
				e.preventDefault();
				this.send();
			}
		});
		// auto-grow textarea
		this.$input.on('input', function () {
			this.style.height = 'auto';
			this.style.height = Math.min(this.scrollHeight, 160) + 'px';
		});
	}

	greet() {
		this.addBubble(
			'assistant',
			__('Hi {0} 👋 Ask me about your ERPNext data — invoices, orders, stock, accounts, HR — or company policy. I only see what your permissions allow, and I never change anything.',
				[frappe.session.user_fullname || ''])
		);
	}

	addBubble(role, text) {
		const cls = role === 'user' ? 'hra-user' : 'hra-assistant';
		const $b = $(`<div class="hra-bubble ${cls}"></div>`);
		$b.text(text);
		this.$messages.append($b);
		this.scrollDown();
		return $b;
	}

	typing() {
		const $t = $('<div class="hra-bubble hra-assistant hra-typing">…</div>');
		this.$messages.append($t);
		this.scrollDown();
		return $t;
	}

	scrollDown() {
		this.$messages.scrollTop(this.$messages[0].scrollHeight);
	}

	send() {
		if (this.busy) return;
		const text = (this.$input.val() || '').trim();
		if (!text) return;

		this.addBubble('user', text);
		this.history.push({ role: 'user', content: text });
		this.$input.val('').css('height', 'auto');

		this.busy = true;
		this.$send.prop('disabled', true);
		const $typing = this.typing();

		frappe.call({
			method: 'erp_assistant.erp_assistant.api.chat',
			args: {
				message: text,
				history: JSON.stringify(this.history.slice(0, -1)), // prior turns only
			},
			callback: (r) => {
				$typing.remove();
				const reply = (r.message && r.message.reply) || __('(no response)');
				this.addBubble('assistant', reply);
				this.history.push({ role: 'assistant', content: reply });
			},
			error: () => {
				$typing.remove();
				this.addBubble('assistant', __('Sorry — something went wrong reaching the assistant.'));
			},
			always: () => {
				this.busy = false;
				this.$send.prop('disabled', false);
				this.$input.focus();
			},
		});
	}
}
