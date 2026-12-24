"""Ready-made areas, groups and rules for twelve kinds of site: a starting point to drag into shape on the plan.

A star marks an area that usually has walls around it. Behind each group: the numbers of the areas it may enter.
"""
ALL = "123456"
SITE_TYPES = {
    "restaurant": ("Restaurant", ["Kitchen*", "Dining area", "Bar", "Store*", "Host desk", "Outdoor seating"],
                   {"Manager": ALL, "Kitchen team": "14", "Waiter": "1256", "Bartender": "234"}),
    "hotel": ("Hotel or resort", ["Reception", "Guest rooms*", "Kitchen*", "Restaurant", "Store*", "Pool"],
              {"Manager": ALL, "Front desk": "1", "Housekeeping": "125", "Kitchen team": "35", "Waiter": "34"}),
    "office": ("Office", ["Reception", "Open office", "Server room*", "Meeting room*", "Pantry", "Records room*"],
               {"Manager": ALL, "Employee": "1245", "IT team": "12345", "Visitor": "14"}),
    "factory": ("Factory", ["Gate", "Assembly line", "Machine area", "Raw material", "Quality check", "Dispatch"],
                {"Supervisor": ALL, "Operator": "123", "Store team": "146", "Visitor": "1", "Tool": "23"}),
    "warehouse": ("Warehouse", ["Loading dock", "Racks A", "Racks B", "Packing", "Cold storage*", "Office*"],
                  {"Manager": ALL, "Picker": "1234", "Driver": "1", "Forklift": "123", "Pallet": "12345"}),
    "hospital": ("Hospital", ["Reception", "Ward*", "ICU*", "Pharmacy*", "Operation theatre*", "Equipment store*"],
                 {"Doctor": ALL, "Nurse": "1236", "Pharmacist": "14", "Visitor": "12", "Equipment": "2356"}),
    "school": ("School or college", ["Gate", "Classrooms*", "Laboratory*", "Library*", "Staff room*", "Playground"],
               {"Admin": ALL, "Teacher": ALL, "Support team": "1246", "Visitor": "1", "Equipment": "23"}),
    "shop": ("Shop or mall", ["Entrance", "Sales floor", "Billing", "Stock room*", "Office*", "Loading area"],
             {"Manager": ALL, "Sales team": "123", "Stock team": "1246", "Trolley": "123"}),
    "event": ("Event or exhibition", ["Entry", "Main hall", "Backstage*", "Stalls", "Food court", "Control room*"],
              {"Organiser": ALL, "Crew": "12345", "Exhibitor": "1245", "Guest": "1245"}),
    "home": ("Home", ["Living room*", "Kitchen*", "Bedroom*", "Study*", "Balcony*", "Garage*"],
             {"Family": ALL, "Pet": "14", "Item": "12346"}),
    "general": ("Any other site", ["Entrance", "Work area", "Restricted area*", "Storage*", "Meeting room*", "Outdoor"],
                {"Manager": ALL, "Staff": "12456", "Visitor": "125", "Equipment": "24"}),
    "empty": ("One area for the whole plan", ["Whole area"], {"Everyone": "1"}),
}
COLORS = ["#3d4f52", "#8a5a00", "#0b6e75", "#5b4bb5", "#2c6fb0", "#9a3f6b"]


def grid(n, columns=3, edge=0.03):
    """Outlines (fractions of the plan) for n areas in even rows. The last row is stretched if it is not full."""
    out, rows = [], -(-n // columns)
    for i in range(n):
        row, column = divmod(i, columns)
        wide = min(columns, n - row * columns)
        x, y, w, h = edge + (1 - 2 * edge) * column / wide, edge + (1 - 2 * edge) * row / rows, (1 - 2 * edge) / wide, (1 - 2 * edge) / rows
        out.append([[round(a, 4), round(b, 4)] for a, b in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))])
    return out
