import { formatDateTime } from "../utils/format";
import { deviceAuthorization } from "../utils/apiData";
import { Badge, EmptyState, Table, Td, Th, Tr } from "./ui";

/** Displays only fields supplied by GET /devices. */
export function DeviceTable({ devices, className }) {
  if (!devices?.length) {
    return (
      <EmptyState
        title="No devices found"
        message="The API returned no registered devices."
      />
    );
  }

  return (
    <Table className={className}>
      <thead>
        <tr>
          <Th>Device ID</Th>
          <Th>Type</Th>
          <Th>Authorization</Th>
          <Th>Registered</Th>
        </tr>
      </thead>
      <tbody>
        {devices.map((device, index) => {
          const authorization = deviceAuthorization(device);
          return (
            <Tr key={device.device_id ?? `device-${index}`}>
              <Td>
                <span className="hash text-sm font-medium text-cyan-300">
                  {device.device_id || "Unavailable"}
                </span>
              </Td>
              <Td>{device.device_type || "Unavailable"}</Td>
              <Td>
                <Badge tone={authorization.tone}>{authorization.label}</Badge>
              </Td>
              <Td>{device.created_at ? formatDateTime(device.created_at) : "Unavailable"}</Td>
            </Tr>
          );
        })}
      </tbody>
    </Table>
  );
}
