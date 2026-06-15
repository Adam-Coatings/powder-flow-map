# Powder Line Labor Flow Map

This repo contains an editable draw.io workflow map for understanding the powder coating operation, labor flow, table/cart/rack movement, bottlenecks, rush-job pressure, and staffing needs.

This is an operational floor-review document, not a marketing diagram. It is meant to help Adam and supervisors see where parts, people, tables, carts, racks, tooling, QC, pack-out, and shipping deadlines collide.

## Main File

Open this file in draw.io / diagrams.net:

`diagrams/PowderLine_Labor_Flow_Map_v1.drawio`

The diagram is stored as editable draw.io XML. Do not replace it with a PNG, SVG, PDF, screenshot, or one large image.

## Diagram Pages

1. **Current-State Powder Flow**  
   A left-to-right process map from Incoming / Holding through Shipping / Truck Deadline. It shows normal flow, rework loops, and visible constraint points like missing parts, hot list overrides, tooling shortages, color changes, no table availability, pack-out labor shortages, and truck pressure.

2. **Labor Swimlane by Role**  
   A role-based view of who touches work before, during, and after the line. Use it to compare current people assigned against people actually needed and to document handoff pain points.

3. **Table / Cart / Rack Movement Map**  
   A movement map for tables, carts, racks, forklift moves, waiting zones, hot jobs, and blocked assets. This page is the main tool for explaining why labor feels short when tables, racks, tooling, carts, or pack-out get out of phase.

4. **Bottleneck / Rush Job Map + Staffing Scenarios**  
   A disruption map plus scenario boxes for Minimum Day, Normal Day, Heavy Pack-Out Day, Rush Job Day, and Absence Recovery Day. Use this page to compare planned staffing against what the floor actually needs under different conditions.

5. **Plant Layout Underlay**  
   A plant floor-plan page with the image embedded directly into the draw.io file. The floor plan sits on the locked **Floor Plan Underlay** layer at reduced opacity, and the starter palette sits on the **Powder Flow Overlay** layer.

## Plant Layout Underlay

The floor plan from `assets/plant-layout-underlay.jpg` is embedded into the draw.io XML as a base64 data URI, so the diagram remains portable even when opened away from this repo.

During review, move or copy the overlay shapes on the **Powder Flow Overlay** layer onto the layout to mark people, tables, carts, racks, bottlenecks, hot jobs, wait zones, QC points, and pack-out points.

The **Floor Plan Underlay** layer should stay locked and should not be edited during normal floor review. Adjust the underlay only when replacing or correcting the plant layout itself.

## How To Review

Open the `.drawio` file with Adam, a supervisor, and floor leads. Walk through the pages in order:

1. Confirm the station names and order of operations.
2. Mark where work waits, backs up, or gets reworked.
3. Move or duplicate the table/cart/rack icons on page 3 to show the real asset flow.
4. Use page 5 to place overlay markers directly onto the plant floor plan.
5. Fill in the staffing placeholders with current people assigned and people actually needed.
6. Record floor findings in `notes/FLOOR_REVIEW_NOTES.md`.

## Future Edits

Make future changes directly in draw.io so the map stays editable. Keep text short, practical, and specific to floor operations. If exporting images for discussion, keep the `.drawio` XML as the source of truth.
