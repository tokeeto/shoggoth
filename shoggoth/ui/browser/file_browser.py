"""
File browser widget showing the open projects' cards, encounter sets,
and guides, in a grouped tree view, a folder view, or a flat sortable list.
"""
from contextlib import contextmanager

from PySide6.QtCore import Qt, Signal
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QLineEdit, QStackedWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from shoggoth.card import natural_sort_key
from shoggoth.i18n import tr
from shoggoth.ui.browser.drag_drop import CompactLeafDelegate, DraggableTreeWidget
from shoggoth.ui.browser.folder_spec import build_folder_tree_spec
from shoggoth.ui.browser.tree_spec import build_tree_spec, card_display_name, node_scope
from shoggoth.ui.browser.tree_sync import TreeSync


class FileBrowser(QWidget):
    """File browser widget showing project files"""

    card_selected = Signal(object)  # Emits card object
    encounter_selected = Signal(object)  # Emits encounter object
    project_selected = Signal(object)  # Emits project object
    guide_selected = Signal(object)  # Emits guide object
    locations_selected = Signal(object)  # Emits encounter set for location view
    story_selected = Signal(object)  # Emits encounter set for story view
    encounter_cards_selected = Signal(object)  # Emits encounter set for encounter view
    active_project_changed = Signal(object)  # Emits project when active project changes

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)

        # Title
        title = QLabel(tr("TREE_CARDS"))
        title.setStyleSheet("font-size: 20pt; font-weight: bold; padding: 4px;")
        layout.addWidget(title)

        # Sort controls (card list view only, hidden by default)
        self.sort_row = QWidget()
        sort_layout = QHBoxLayout(self.sort_row)
        sort_layout.setContentsMargins(4, 0, 4, 4)
        sort_layout.addWidget(QLabel(tr("SORT_BY")))
        self.sort_combo = QComboBox()
        self.sort_combo.addItem(tr("SORT_PROJECT_NUMBER"), "project_number")
        self.sort_combo.addItem(tr("SORT_NAME"), "name")
        sort_layout.addWidget(self.sort_combo)
        self.sort_row.hide()
        layout.addWidget(self.sort_row)

        # Filter controls (card list view only, hidden by default)
        self.filter_row = QWidget()
        filter_layout = QHBoxLayout(self.filter_row)
        filter_layout.setContentsMargins(4, 0, 4, 4)
        filter_layout.addWidget(QLabel(tr("TREE_FILTER_TYPE")))
        self.type_filter_combo = QComboBox()
        self.type_filter_combo.addItem(tr("TREE_FILTER_ALL_TYPES"), None)
        filter_layout.addWidget(self.type_filter_combo)
        self.name_filter_edit = QLineEdit()
        self.name_filter_edit.setPlaceholderText(tr("TREE_FILTER_NAME_PLACEHOLDER"))
        self.name_filter_edit.setClearButtonEnabled(True)
        filter_layout.addWidget(self.name_filter_edit, 1)
        self.filter_row.hide()
        layout.addWidget(self.filter_row)

        # Tree widget with drag and drop support
        self.tree = DraggableTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setItemDelegate(CompactLeafDelegate(self.tree))
        self.tree.currentItemChanged.connect(self._on_tree_current_changed)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_context_menu)

        # Flat card list tree
        self.list_tree = QTreeWidget(self)
        self.list_tree.setHeaderHidden(True)
        self.list_tree.currentItemChanged.connect(self._on_list_current_changed)

        # Stack the two views
        self.stacked = QStackedWidget()
        self.stacked.addWidget(self.tree)       # index 0: tree view
        self.stacked.addWidget(self.list_tree)  # index 1: card list view
        layout.addWidget(self.stacked)

        self.setLayout(layout)
        self._projects = []  # List of open projects
        self._active_project = None  # The active project for operations
        self.sync = TreeSync()  # node_id -> item map and incremental updates
        self._view_mode = 'tree'  # 'tree', 'folders' or 'list'
        self.hide_empty_categories = True  # the setting of that name; see set_hide_empty_categories
        self._programmatic_select = False  # suppresses currentItemChanged during setCurrentItem
        self._selected_node_ids = set()  # tree selection as of the last selection change
        self._propagating_selection = False

        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        self.type_filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        self.name_filter_edit.textChanged.connect(self._on_filter_changed)

        # Context menu handler
        from shoggoth.ui.tree_context_menu import TreeContextMenu
        self.context_menu = TreeContextMenu(self)

    @property
    def _project(self):
        """Compatibility property - returns active project"""
        return self._active_project

    def set_project(self, project):
        """Set a single project (clears others) - for backward compatibility"""
        self._projects = [project] if project else []
        self._active_project = project
        self.sync.clear()
        self._full_rebuild()

    def add_project(self, project):
        """Add a project to the browser. If first project, make it active."""
        if project in self._projects:
            # Already open - just make it active
            self.set_active_project(project)
            return

        self._projects.append(project)
        if self._active_project is None:
            self._active_project = project

        self._full_rebuild()
        self.active_project_changed.emit(self._active_project)

    def remove_project(self, project):
        """Remove a project from the browser"""
        if project not in self._projects:
            return

        self._projects.remove(project)

        # If we removed the active project, select another
        if self._active_project == project:
            self._active_project = self._projects[0] if self._projects else None
            self.active_project_changed.emit(self._active_project)

        self._full_rebuild()

    def set_active_project(self, project):
        """Set the active project for operations"""
        if project not in self._projects:
            return
        if self._active_project == project:
            return

        self._active_project = project
        self._update_active_project_display()
        self.active_project_changed.emit(project)

    def _update_active_project_display(self):
        """Update visual indicators for active project"""
        # Update all project nodes to show/hide bold
        for project in self._projects:
            node_id = f'project:{project.file_path}'
            if node_id in self.sync.node_map:
                item = self.sync.node_map[node_id]
                font = item.font(0)
                font.setBold(project == self._active_project)
                item.setFont(0, font)

    def get_project_for_card(self, card):
        """Find which project a card belongs to"""
        for project in self._projects:
            if project.get_card(card.id):
                return project
        return None

    @staticmethod
    def _node_id(item):
        data = item.data(0, Qt.UserRole) if item is not None else None
        return data.get('node_id') if data else None

    def _find_node(self, widget, node_id):
        if widget is self.tree:
            item = self.sync.node_map.get(node_id)
            # the map can hold an item that was taken out of the tree
            if item is not None and item.treeWidget() is self.tree:
                return item
            return None
        for item in self._iterate_items(widget.invisibleRootItem()):
            if self._node_id(item) == node_id:
                return item
        return None

    @contextmanager
    def _keeping_selection(self):
        """Rebuilding or re-sorting the tree takes items out and puts them
        back. When the current item is taken out, Qt silently makes a
        neighbour current, which would open that neighbour in the editor
        (e.g. after renaming and saving a card). Suppress that, then put the
        current item and selection back by node id."""
        state = []
        for widget in (self.tree, self.list_tree):
            state.append((
                widget,
                self._node_id(widget.currentItem()),
                [n for n in map(self._node_id, widget.selectedItems()) if n],
                widget.verticalScrollBar().value(),
            ))
        was_programmatic = self._programmatic_select
        was_propagating = self._propagating_selection
        self._programmatic_select = True
        self._propagating_selection = True
        try:
            yield
        finally:
            try:
                for widget, current_id, selected_ids, scroll in state:
                    self._restore_selection(widget, current_id, selected_ids, scroll)
            finally:
                self._programmatic_select = was_programmatic
                self._propagating_selection = was_propagating
            self._selected_node_ids = {
                n for n in map(self._node_id, self.tree.selectedItems()) if n}

    def _restore_selection(self, widget, current_id, selected_ids, scroll):
        widget.verticalScrollBar().setValue(scroll)
        current = self._find_node(widget, current_id) if current_id else None
        if current_id and self._node_id(widget.currentItem()) == current_id \
                and set(selected_ids) == {self._node_id(i) for i in widget.selectedItems()}:
            return  # nothing moved
        widget.clearSelection()
        if current is not None:
            self._expand_to_item(current)
            widget.setCurrentItem(current, 0, QItemSelectionModel.NoUpdate)
            widget.scrollToItem(current, QAbstractItemView.EnsureVisible)
        else:
            # the current element is gone (or there was none): don't leave
            # a stand-in highlighted that isn't what the editor shows
            widget.setCurrentItem(None)
        for node_id in selected_ids:
            item = self._find_node(widget, node_id)
            if item is not None:
                item.setSelected(True)

    def refresh(self):
        """Smart refresh - only update what has changed. Never changes the
        current item (and so never navigates away from the open card)."""
        with self._keeping_selection():
            self._refresh()

    def _refresh(self):
        if self._view_mode == 'list':
            self._build_card_list()
            return

        if not self._projects:
            self.tree.clear()
            self.sync.clear()
            return

        # If tree is empty, do a full rebuild
        if self.tree.topLevelItemCount() == 0:
            self._full_rebuild()
            return

        # Build desired tree specification for all projects
        desired_specs = [self._build_spec(project) for project in self._projects]

        # Remove extra projects if any were closed
        while self.tree.topLevelItemCount() > len(desired_specs):
            removed_item = self.tree.takeTopLevelItem(self.tree.topLevelItemCount() - 1)
            self.sync.forget_item(removed_item)

        # Apply incremental updates to each project root
        for i, spec in enumerate(desired_specs):
            if i < self.tree.topLevelItemCount():
                root_item = self.tree.topLevelItem(i)
                self.sync.sync_item(root_item, spec)
            else:
                # New project added
                root_item = self.sync.create_item(spec)
                self.tree.addTopLevelItem(root_item)
                root_item.setExpanded(True)

    def _build_spec(self, project):
        """The desired tree state for a project in the current view mode"""
        if self._view_mode == 'folders':
            return build_folder_tree_spec(project, hide_empty=self.hide_empty_categories)
        return build_tree_spec(project, hide_empty=self.hide_empty_categories)

    def set_hide_empty_categories(self, hide):
        """Show or hide groups without cards (encounter set groups, classes)"""
        hide = bool(hide)
        if hide != self.hide_empty_categories:
            self.hide_empty_categories = hide
            self.refresh()

    def rebuild(self):
        """Rebuild the whole tree from scratch, for when a project's identity in
        the tree changed (its file was replaced or moved) and the incremental
        `refresh()` can't match up the old nodes."""
        self._full_rebuild()

    def _full_rebuild(self):
        """Do a complete tree rebuild (used for initial load or project change)"""
        with self._keeping_selection():
            self._rebuild_items()

    def _rebuild_items(self):
        self.tree.clear()
        self.sync.clear()

        if not self._projects:
            if self._view_mode == 'list':
                self._build_card_list()
            return

        for project in self._projects:
            spec = self._build_spec(project)
            root_item = self.sync.create_item(spec)
            self.tree.addTopLevelItem(root_item)
            root_item.setExpanded(True)

            # Set bold for active project
            if project == self._active_project:
                font = root_item.font(0)
                font.setBold(True)
                root_item.setFont(0, font)

        if self._view_mode == 'list':
            self._build_card_list()

    def update_card_node(self, card_id, project=None):
        """Update a single card node by its ID without rebuilding the tree"""
        node_id = f'card:{card_id}{node_scope(project)}'
        if node_id not in self.sync.node_map:
            # Card not in tree, might need full refresh
            return False

        item = self.sync.node_map[node_id]
        data = item.data(0, Qt.UserRole)
        if not data or data.get('type') != 'card':
            return False

        card = data.get('data')
        if not card:
            return False

        include_level = not card.encounter
        display_name = '● ' + card_display_name(card, include_level)

        # Update only if changed
        if item.text(0) != display_name:
            item.setText(0, display_name)

        return True

    def get_card_item(self, card_id, project=None):
        """Get the tree item for a card by ID"""
        node_id = f'card:{card_id}{node_scope(project)}'
        return self.sync.node_map.get(node_id)

    def select_item_in_tree(self, item_id):
        """Find and select an item in the tree by ID, expanding parents. A
        modification and its parent share ids: the active project's wins."""
        matches = []
        for item in self._iterate_items(self.tree.invisibleRootItem()):
            data = item.data(0, Qt.UserRole)
            if data and data.get('data'):
                if hasattr(data['data'], 'id') and str(data['data'].id) == str(item_id):
                    matches.append(item)
        if not matches:
            return False

        def in_active_project(item):
            element = item.data(0, Qt.UserRole)['data']
            return getattr(element, 'project', element) is self._active_project

        item = next((m for m in matches if in_active_project(m)), matches[0])
        self._expand_to_item(item)
        self._programmatic_select = True
        try:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)
        finally:
            self._programmatic_select = False
        return True

    def _iterate_items(self, root_item):
        """Recursively iterate all items in tree"""
        for i in range(root_item.childCount()):
            child = root_item.child(i)
            yield child
            yield from self._iterate_items(child)

    @staticmethod
    def _expand_to_item(item):
        """Expand all parent items to make item visible"""
        parent = item.parent()
        while parent:
            parent.setExpanded(True)
            parent = parent.parent()

    def _on_tree_current_changed(self, current, previous):
        if current and not self._programmatic_select:
            self.on_item_clicked(current, 0)

    def _on_list_current_changed(self, current, previous):
        if current and not self._programmatic_select:
            self._on_list_item_clicked(current, 0)

    @staticmethod
    def _is_project_item(item):
        data = item.data(0, Qt.UserRole)
        return bool(data) and data.get('type') == 'project'

    def _on_tree_selection_changed(self):
        """Keep group selections whole: selecting a group marks all of its
        descendants (so it's visible what a multi-selection action will
        touch), deselecting a group unmarks them, and deselecting a child
        unmarks its groups. Project roots are exempt - selecting one would
        otherwise mark the entire project."""
        if self._propagating_selection:
            return

        def node_ids(items):
            return {data['node_id'] for data in (i.data(0, Qt.UserRole) for i in items)
                    if data and data.get('node_id')}

        current = node_ids(self.tree.selectedItems())
        added = current - self._selected_node_ids
        removed = self._selected_node_ids - current
        node_map = self.sync.node_map

        self._propagating_selection = True
        try:
            for node_id in removed:
                item = node_map.get(node_id)
                if item is None:
                    continue
                if not self._is_project_item(item):
                    for child in self._iterate_items(item):
                        child.setSelected(False)
                parent = item.parent()
                while parent is not None and not self._is_project_item(parent):
                    parent.setSelected(False)
                    parent = parent.parent()
            for node_id in added:
                item = node_map.get(node_id)
                if item is None or not item.isSelected() or self._is_project_item(item):
                    continue
                for child in self._iterate_items(item):
                    child.setSelected(True)
        finally:
            self._propagating_selection = False

        self._selected_node_ids = node_ids(self.tree.selectedItems())

    def selected_entries(self):
        """The top-most selected tree items: selected items none of whose
        ancestors are selected. Project roots are ignored."""
        def is_marked(item):
            return item.isSelected() and not self._is_project_item(item)

        result = []
        for item in self.tree.selectedItems():
            if not is_marked(item):
                continue
            parent = item.parent()
            while parent is not None and not is_marked(parent):
                parent = parent.parent()
            if parent is None:
                result.append(item)
        return result

    def switch_view(self, mode, sort_order=None):
        """Switch sidebar between 'tree', 'folders' and 'list' view."""
        self._view_mode = mode
        if sort_order is not None:
            idx = self.sort_combo.findData(sort_order)
            if idx >= 0:
                self.sort_combo.blockSignals(True)
                self.sort_combo.setCurrentIndex(idx)
                self.sort_combo.blockSignals(False)
        if mode == 'list':
            self.stacked.setCurrentIndex(1)
            self.sort_row.show()
            self.filter_row.show()
            self._build_card_list()
        else:
            self.stacked.setCurrentIndex(0)
            self.sort_row.hide()
            self.filter_row.hide()
            self._full_rebuild()

    def _on_filter_changed(self, *_args):
        """Handle name/type filter changes; rebuild list if in list mode."""
        if self._view_mode == 'list':
            self._build_card_list()

    def _populate_type_filter(self, all_cards):
        """Refresh the type filter dropdown with the card types
        present across open projects, preserving the current selection."""
        current = self.type_filter_combo.currentData()
        types = sorted({card.card_type for card in all_cards} - {''})

        self.type_filter_combo.blockSignals(True)
        self.type_filter_combo.clear()
        self.type_filter_combo.addItem(tr("TREE_FILTER_ALL_TYPES"), None)
        for card_type in types:
            self.type_filter_combo.addItem(card_type.replace('_', ' ').title(), card_type)
        idx = self.type_filter_combo.findData(current)
        self.type_filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.type_filter_combo.blockSignals(False)

    def _build_card_list(self):
        """Populate the flat card list view, one section per project."""
        with self._keeping_selection():
            self._build_list_items()

    def _build_list_items(self):
        self.list_tree.clear()
        sort_order = self.sort_combo.currentData()
        name_filter = self.name_filter_edit.text().strip().lower()

        cards_by_project = [(project, list(project.cards)) for project in self._projects]
        self._populate_type_filter([card for _, cards in cards_by_project for card in cards])
        type_filter = self.type_filter_combo.currentData()

        for project, cards in cards_by_project:
            proj_item = QTreeWidgetItem([project.name])
            proj_item.setData(0, Qt.UserRole, {
                'type': 'project', 'data': project,
                'node_id': f'project:{project.file_path}'
            })
            font = proj_item.font(0)
            font.setBold(project == self._active_project)
            proj_item.setFont(0, font)

            if sort_order == 'name':
                cards.sort(key=lambda c: c.name.lower())
            else:
                cards.sort(key=lambda c: (natural_sort_key(c.data.get('project_number') or 0), c.name.lower()))

            for card in cards:
                if type_filter and card.card_type != type_filter:
                    continue
                if name_filter and name_filter not in card.name.lower():
                    continue

                pnum = card.data.get('project_number', '')
                if pnum and sort_order == 'project_number':
                    display = f"{pnum}: {card.name}"
                else:
                    display = card.name
                if card.dirty:
                    display = '● ' + display
                card_item = QTreeWidgetItem([display])
                card_item.setData(0, Qt.UserRole, {
                    'type': 'card', 'data': card,
                    'node_id': f'card:{card.id}{node_scope(card.project)}'
                })
                proj_item.addChild(card_item)

            self.list_tree.addTopLevelItem(proj_item)
            proj_item.setExpanded(True)
            if proj_item.childCount() == 0 and (name_filter or type_filter):
                proj_item.setHidden(True)

    def _on_list_item_clicked(self, item, column):
        """Handle click in card list view."""
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        item_type = data['type']
        item_data = data['data']
        if item_type == 'card':
            self.card_selected.emit(item_data)
        elif item_type == 'project':
            self.set_active_project(item_data)
            self.project_selected.emit(item_data)

    def _on_sort_changed(self, index):
        """Handle sort order change; rebuild list if in list mode."""
        if self._view_mode == 'list':
            self._build_card_list()

    def on_item_clicked(self, item, column):
        """Handle tree item click"""
        data = item.data(0, Qt.UserRole)
        if not data:
            return

        item_type = data['type']
        item_data = data['data']

        if item_type == 'project':
            # Clicking a project sets it as active
            self.set_active_project(item_data)
            self.project_selected.emit(item_data)
        elif item_type == 'encounter':
            self.encounter_selected.emit(item_data)
        elif item_type == 'card':
            self.card_selected.emit(item_data)
        elif item_type == 'guide':
            self.guide_selected.emit(item_data)
        elif item_type == 'locations':
            self.locations_selected.emit(item_data)
        elif item_type == 'category' and data.get('group') == 'story':
            self.story_selected.emit(item_data)
        elif item_type == 'category' and data.get('group') == 'encounter':
            self.encounter_cards_selected.emit(item_data)

    def on_context_menu(self, position):
        """Handle context menu request"""
        item = self.tree.itemAt(position)
        if item:
            # Convert position to global coordinates
            global_pos = self.tree.viewport().mapToGlobal(position)
            if item.isSelected() and len(self.selected_entries()) > 1:
                self.context_menu.show_selection_menu(self.tree.selectedItems(), global_pos)
            else:
                self.context_menu.show_context_menu(item, global_pos)
