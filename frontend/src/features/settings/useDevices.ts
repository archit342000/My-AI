import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { devicesApi, devicesKeys } from '../../api/devices';

/** The caller's paired devices, newest first. */
export function useDevices() {
  return useQuery({ queryKey: devicesKeys.list, queryFn: devicesApi.list });
}

/** Revokes a device, then refreshes the list (also after a 404: the device is already gone). */
export function useRevokeDevice() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => devicesApi.revoke(id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: devicesKeys.list }),
  });
}

/**
 * Creates a pairing. Its result holds the device token and the access secret, so this mutation is the
 * only owner of it: `gcTime: 0` drops it from the cache once nothing observes it, and the dialog calls
 * `reset()` when it closes. The list refresh is not returned: TanStack Query waits for a returned
 * promise before it marks the mutation successful, which would hold the QR code back until the list loaded.
 */
export function useCreateDevice() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => devicesApi.create(name),
    gcTime: 0,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: devicesKeys.list });
    },
  });
}
