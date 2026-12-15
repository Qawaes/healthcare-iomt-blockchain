class NodeRegistry:

    def __init__(self):
        self.nodes = {}


    def register_node(self, identity, authorized=None):

        if identity.node_id in self.nodes:
            raise ValueError("Node already registered.")

        if authorized is not None:
            identity.authorized = authorized

        self.nodes[identity.node_id] = identity


    def is_authorized(self, node_id):

        identity = self.nodes.get(node_id)

        if identity is None:
            return False

        return identity.authorized


    def get_node(self, node_id):

        return self.nodes.get(node_id)


    def revoke_node(self, node_id):

        identity = self.get_node(node_id)

        if identity is None:
            raise ValueError("Node not found.")

        identity.revoke()


    def restore_node(self, node_id):

        identity = self.get_node(node_id)

        if identity is None:
            raise ValueError("Node not found.")

        identity.restore()


    def list_nodes(self):

        return [
            identity.to_dict()
            for identity in self.nodes.values()
        ]