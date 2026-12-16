"""Order saved configuration menus without changing their stored identities."""

from PySide6.QtCore import Qt

_LABEL_ROLE = Qt.ItemDataRole.UserRole + 10
_CURRENT_TAG = " - current - "


def saved_setup_label(dropdown, index):
    return dropdown.itemData(index, _LABEL_ROLE) or dropdown.itemText(index)


def order_saved_setups(dropdowns, selected_index):
    dropdowns = [dropdown for dropdown in dropdowns if dropdown is not None]
    model = dropdowns[0].model()
    rows = list(range(1, model.rowCount()))
    blocked = [(dropdown, dropdown.blockSignals(True)) for dropdown in dropdowns]
    try:
        for row in rows:
            item = model.item(row)
            label = item.data(_LABEL_ROLE)
            if label is None:
                label = item.text()
                item.setData(label, _LABEL_ROLE)
            item.setText(label + _CURRENT_TAG if row == selected_index else label)
        rows.sort(key=lambda row: (row != selected_index,
                                   model.item(row).data(_LABEL_ROLE).casefold(),
                                   model.item(row).data(_LABEL_ROLE)))
        if rows != list(range(1, model.rowCount())):
            items = {row: model.takeRow(row) for row in reversed(range(1, model.rowCount()))}
            for row in rows:
                model.appendRow(items[row])
        new_index = rows.index(selected_index) + 1 if selected_index in rows else 0
        for dropdown in dropdowns:
            dropdown.setCurrentIndex(new_index)
        return new_index
    finally:
        for dropdown, previous in blocked:
            dropdown.blockSignals(previous)
