// Replaces the browser's <select> popup with a styled menu. The <select> stays in the form and holds the value.
const make = (tag, props) => Object.assign(document.createElement(tag), props);
const all = [];

function dropdown(select) {
  const button = make('button', { type: 'button', className: 'select', ariaHasPopup: 'listbox' });
  const menu = make('div', { className: 'menu', popover: 'auto', role: 'listbox', ariaLabel: select.ariaLabel || select.name });
  select.hidden = true;
  select.after(button);
  (select.closest('dialog') || document.body).append(menu);
  button.popoverTargetElement = menu;
  const sync = () => { button.textContent = select.selectedOptions[0]?.textContent || ''; };

  const item = option => make('button', {
    type: 'button', role: 'option', textContent: option.textContent, ariaSelected: String(option.selected),
    onclick: () => {
      select.value = option.value;
      sync();
      select.dispatchEvent(new Event('change', { bubbles: true }));
      menu.hidePopover();
      button.focus();
    },
  });
  menu.addEventListener('beforetoggle', e => {
    if (e.newState !== 'open') return;
    menu.replaceChildren(...[...select.children].flatMap(node => node.tagName === 'OPTGROUP'
      ? [make('p', { textContent: node.label }), ...[...node.children].map(item)] : [item(node)]));
  });
  menu.addEventListener('toggle', e => {
    if (e.newState !== 'open') return;
    // Below the button when there is room, otherwise above it, and never off the screen.
    const at = button.getBoundingClientRect();
    menu.style.minWidth = at.width + 'px';
    const { offsetWidth: w, offsetHeight: h } = menu;
    menu.style.left = Math.max(8, Math.min(at.left, innerWidth - w - 8)) + 'px';
    menu.style.top = (at.bottom + h + 8 < innerHeight ? at.bottom + 4 : Math.max(8, at.top - h - 4)) + 'px';
    menu.querySelector('[aria-selected=true]')?.focus();
  });
  menu.addEventListener('keydown', e => {
    const options = [...menu.querySelectorAll('button')], i = options.indexOf(document.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      options[(i + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length].focus();
    } else if (e.key === 'Escape') { e.preventDefault(); menu.hidePopover(); button.focus(); }
  });
  all.push(sync);
  sync();
}
const syncDropdowns = () => all.forEach(sync => sync());
